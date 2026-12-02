"""Tests for make_vet_evidence_test_drop.py. Run in the intake-tools image: run-tests.sh helpers."""
import hashlib
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SEED = os.path.join(HERE, "..", "..", "..", "seed", "vetting")
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(SEED, "bin"))

import drop_map  # noqa: E402
import evidence  # noqa: E402
import make_vet_evidence_test_drop as m  # noqa: E402

SRC_RPM = "drop-20261126-180-rpm"
SRC_OCI = "drop-20261126-180-oci"
NEW_RPM = "drop-20261126-7123456-rpm"
NEW_OCI = "drop-20261126-6123456-oci"
PID = "almalinux-10-baseos"
IMG_PID = "bootc-base"
IMG_A = "content/oci/%s--0123456789abcdef" % IMG_PID
IMG_B = "content/oci/%s--fedcba9876543210" % IMG_PID
GPG = os.path.join(SEED, "tests", "fixtures", "gpg")
ALMA_KEY = os.path.join(SEED, "tests", "fixtures", "rpmkeys", "alma-key.asc")
REPO_KEY = os.path.join(GPG, "repo-key.asc")
ALMA_FPR = "EE6DB7B98F5BF5EDD9DA0DE5DEE5C11CC2A1E572"
REPO_FPR = "F6403F6544A38863DAA0B6E03F01618A51312F3F"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _jb(obj):
    return (json.dumps(obj, sort_keys=True, indent=1) + "\n").encode("utf-8")


def _slurp(path):
    with open(path, "rb") as f:
        return f.read()


def _tree(root):
    found = {}
    for dirpath, _d, names in os.walk(root):
        for n in names:
            found[os.path.relpath(os.path.join(dirpath, n), root).replace(os.sep, "/")] = _slurp(
                os.path.join(dirpath, n))
    return found


def _ev_record(eco, pid, role, dpath, data):
    return {"schema_version": 1, "product_id": pid, "ecosystem": "evidence", "evidence_for": eco,
            "evidence_role": role, "source_url": "https://example.invalid/x", "digest": "sha256:" + _sha(data),
            "size_bytes": len(data), "drop_path": dpath, "tool": "t", "catalog_commit": "0" * 40,
            "acquired_at": "2026-11-26T00:00:00Z", "verification": {"method": "sha256", "result": "ok"}}


def make_source(root, kind):
    """A small real-looking drop under root: its SHA256SUMS, index.json, records/ and evidence/."""
    files = {}   # path under the drop -> bytes (records and evidence only)
    content = {}  # path -> bytes (listed in SHA256SUMS, not copied to the source dir)
    index = {"drop": SRC_RPM if kind == "rpm" else SRC_OCI, "files": {}, "images": {}}
    drop = index["drop"]
    if kind == "rpm":
        for name, extra in (("a-1.0-1.el10.x86_64.rpm", {"nevra": "a-1.0-1.el10.x86_64"}),
                            ("repomd.xml", {"metadata_type": "repomd"})):
            path = "content/rpm/%s/%s" % (PID, name)
            data = ("bytes of " + name).encode()
            content[path] = data
            rec = {"schema_version": 1, "ecosystem": "rpm", "product_id": PID, "drop_path": path,
                   "digest": "sha256:" + _sha(data)}
            rec.update(extra)
            files["records/rpm/%s--%s.json" % (PID, name)] = _jb(rec)
            index["files"][path] = "sha256/%s/%s" % (_sha(data), name)
        key = _slurp(ALMA_KEY)
        dpath = "evidence/rpm/%s/gpg-key.asc" % PID
        files[dpath] = key
        files["records/rpm/%s--gpg-key.json" % PID] = _jb(_ev_record("rpm", PID, "gpg-key", dpath, key))
    else:
        for img, seed in ((IMG_A, b"A"), (IMG_B, b"B")):
            name = img.rsplit("/", 1)[1]
            content[img + "/oci-layout"] = b'{"imageLayoutVersion": "1.0.0"}'
            files["records/oci/%s.json" % name] = _jb({
                "schema_version": 1, "ecosystem": "oci", "product_id": IMG_PID, "drop_path": img})
            index["images"][img] = [{"platform": "linux/amd64", "digest": "sha256:" + _sha(seed), "tag": "t"}]
            for role, fname, data in (("index-manifest", "index-manifest.json", json.dumps({"manifests": [], "n": seed.decode()}).encode()),
                                      ("cosign-key", "cosign.pub", b"key " + seed),
                                      ("cosign-signature", "cosign-signature.json", b"sig " + seed)):
                dpath = "evidence/oci/%s/%s" % (name, fname)
                files[dpath] = data
                files["records/oci/%s--%s.json" % (name, role)] = _jb(_ev_record("oci", IMG_PID, role, dpath, data))
    index["evidence"] = {p: "drops/%s/%s" % (drop, p) for p in files if p.startswith("evidence/")}
    listed = sorted([(p, _sha(d)) for p, d in list(files.items()) + list(content.items())])
    sums = "".join("%s  %s\n" % (h, p) for p, h in listed).encode()
    os.makedirs(root, exist_ok=True)
    for path, data in dict(files, SHA256SUMS=sums, **{"index.json": _jb(index)}).items():
        full = os.path.join(root, *path.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(data)
    return files, listed


class FakeNexus:
    """quarantine-raw over a built tree: get and head, as vetting's drop_map and evidence use them."""

    def __init__(self, qdir):
        self.qdir = qdir

    def get(self, repo, path):
        assert repo == "quarantine-raw"
        return _slurp(os.path.join(self.qdir, *path.split("/")))

    def head(self, repo, path):
        return os.path.isfile(os.path.join(self.qdir, *path.split("/")))


class Base(unittest.TestCase):
    kind = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = tmp.name
        self.src = os.path.join(self.top, "src")
        self.out = os.path.join(self.top, "out")
        self.files, self.listed = make_source(self.src, self.kind)

    def read(self, rel):
        return _slurp(os.path.join(self.out, *rel.split("/")))

    def sums(self, drop):
        lines = self.read("q/drops/%s/SHA256SUMS" % drop).decode().splitlines()
        return {ln.split("  ", 1)[1]: ln.split("  ", 1)[0] for ln in lines}

    def ledger(self, drop):
        return json.loads(self.read("ledger/drops/%s.json" % drop))

    def drop_map(self, drop):
        return drop_map.read_drop(FakeNexus(os.path.join(self.out, "q")), drop,
                                  self.ledger(drop)["sums_sha256"])

    def assert_consistent(self, drop, tampered):
        """Everything but the tampered files hashes as it did; each record matches its evidence."""
        sums = self.sums(drop)
        src_sums = dict((p, h) for p, h in self.listed)
        self.assertEqual(sorted(sums), sorted(src_sums))
        for path, sha in sums.items():
            if path in tampered:
                self.assertNotEqual(sha, src_sums[path])
            elif not path.startswith("records/"):
                self.assertEqual(sha, src_sums[path])
            full = "q/drops/%s/%s" % (drop, path)
            if path.startswith(("records/", "evidence/")):
                self.assertEqual(_sha(self.read(full)), sha, path)
        for path in sums:
            if not path.startswith("records/"):
                continue
            rec = json.loads(self.read("q/drops/%s/%s" % (drop, path)))
            if rec["ecosystem"] == "evidence":
                data = self.read("q/drops/%s/%s" % (drop, rec["drop_path"]))
                self.assertEqual(rec["digest"], "sha256:" + _sha(data))
                self.assertEqual(rec["size_bytes"], len(data))
                src_rec = json.loads(self.files[path])
                for k in ("evidence_for", "evidence_role", "product_id", "drop_path", "source_url"):
                    self.assertEqual(rec[k], src_rec[k])
            elif path not in tampered:
                self.assertEqual(self.read("q/drops/%s/%s" % (drop, path)), self.files[path])
        led = self.ledger(drop)
        self.assertEqual(led["name"], drop)
        self.assertEqual(led["status"], "loaded")
        self.assertEqual(led["sums_sha256"], _sha(self.read("q/drops/%s/SHA256SUMS" % drop)))
        self.assertIn("test", led)
        self.assertEqual(led["file_count"], len(sums) + 1)

    def assert_only_out_written(self, before):
        after = _tree(self.top)
        for path, data in before.items():
            self.assertEqual(after[path], data, "source changed: " + path)
        self.assertTrue(all(p.startswith(("src/", "out/")) for p in after))
        self.assertEqual(sorted(p for p in after if p not in before), sorted(
            p for p in after if p.startswith("out/")))


class SwappedKey(Base):
    kind = "rpm"

    def build(self):
        before = _tree(self.top)
        info = m.build(self.src, self.out, NEW_RPM, "swapped-key", REPO_KEY)
        self.assert_only_out_written(before)
        return info

    def test_swaps_the_key_and_reports_it(self):
        info = self.build()
        path = "evidence/rpm/%s/gpg-key.asc" % PID
        key = _slurp(REPO_KEY)
        self.assertEqual(self.read("q/drops/%s/%s" % (NEW_RPM, path)), key)
        self.assertNotEqual(key, self.files[path])
        self.assertEqual(info["tampered"], [{"path": path, "sha256": _sha(key),
                                              "source_sha256": _sha(self.files[path])}])
        self.assertEqual(info["key_fingerprint"], REPO_FPR)
        self.assertEqual(info["tampered_items"], [])
        self.assert_consistent(NEW_RPM, {path, "records/rpm/%s--gpg-key.json" % PID})

    def test_tree_and_upload_order(self):
        info = self.build()
        found = {p for p in _tree(self.top) if p.startswith("out/")}
        want = {"out/q/drops/%s/%s" % (NEW_RPM, p) for p, _ in self.listed
                if p.startswith(("records/", "evidence/"))}
        want |= {"out/q/drops/%s/SHA256SUMS" % NEW_RPM, "out/q/drops/%s/index.json" % NEW_RPM,
                 "out/ledger/drops/%s.json" % NEW_RPM}
        self.assertEqual(found, want)
        put = info["put"]
        self.assertEqual(put[0], "q/drops/%s/SHA256SUMS" % NEW_RPM)
        self.assertEqual(put[-1], "q/drops/%s/index.json" % NEW_RPM)
        self.assertEqual(sorted(put), sorted(p[len("out/"):] for p in want if p.startswith("out/q/")))
        # no product bytes are put: only the drop's own files
        self.assertTrue(all(p.startswith("q/drops/%s/" % NEW_RPM) for p in put))
        self.assertFalse(any(p.startswith("q/sha256/") for p in put))

    def test_index_maps_as_the_intake_writes_them(self):
        self.build()
        index = json.loads(self.read("q/drops/%s/index.json" % NEW_RPM))
        src_index = json.loads(_slurp(os.path.join(self.src, "index.json")))
        self.assertEqual(index["drop"], NEW_RPM)
        self.assertEqual(index["files"], src_index["files"])
        self.assertEqual(index["images"], src_index["images"])
        self.assertEqual(index["evidence"], {"evidence/rpm/%s/gpg-key.asc" % PID:
                                             "drops/%s/evidence/rpm/%s/gpg-key.asc" % (NEW_RPM, PID)})
        self.assertEqual(sorted(index), ["drop", "evidence", "files", "images"])

    def test_vetting_reads_the_drop_and_finds_the_new_key(self):
        self.build()
        dm = self.drop_map(NEW_RPM)  # raises MapError if the drop-level check would fail
        self.assertEqual(len(dm.items), 2)
        for item in dm.items:
            found = evidence.find(dm, item)
            self.assertEqual(list(found), ["gpg-key"])
            loaded = evidence.load(FakeNexus(os.path.join(self.out, "q")), dm, found)
            self.assertEqual(loaded["gpg-key"], _slurp(REPO_KEY))

    def test_key_fingerprints(self):
        self.assertEqual(m.key_fingerprints(_slurp(REPO_KEY)), [REPO_FPR])
        self.assertEqual(m.key_fingerprints(_slurp(ALMA_KEY)), [ALMA_FPR])

    def test_refuses_the_sources_own_key(self):
        with self.assertRaises(ValueError):
            m.build(self.src, self.out, NEW_RPM, "swapped-key", ALMA_KEY)

    def test_refuses_a_private_or_junk_key(self):
        junk = os.path.join(self.top, "junk.asc")
        for text in (b"not a key", b"-----BEGIN PGP PRIVATE KEY BLOCK-----\n\nAAAA\n-----END PGP PRIVATE KEY BLOCK-----\n"):
            with open(junk, "wb") as f:
                f.write(text)
            with self.assertRaises(ValueError):
                m.build(self.src, self.out, NEW_RPM, "swapped-key", junk)
        # a secret-key packet (tag 5) inside a block that calls itself public is refused too
        import base64
        body = base64.b64encode(bytes([0xC5, 0x02, 0x04, 0x00])).decode()
        with open(junk, "wb") as f:
            f.write(("-----BEGIN PGP PUBLIC KEY BLOCK-----\n\n%s\n-----END PGP PUBLIC KEY BLOCK-----\n" % body).encode())
        with self.assertRaises(ValueError):
            m.build(self.src, self.out, NEW_RPM, "swapped-key", junk)
        self.assertFalse(os.path.exists(self.out))

    def test_bad_arguments(self):
        for args in ((NEW_RPM, "bad-index", None),             # bad-index is for -oci
                     (NEW_RPM, "swapped-key", None),           # the key file is needed
                     (NEW_OCI, "swapped-key", REPO_KEY),       # wrong kind suffix
                     ("not-a-drop", "swapped-key", REPO_KEY),
                     (NEW_RPM, "other", REPO_KEY),
                     (SRC_RPM, "swapped-key", REPO_KEY)):      # the source's own name
            with self.assertRaises(ValueError, msg=str(args)):
                m.build(self.src, self.out, *args)
        self.assertFalse(os.path.exists(self.out))

    def test_refuses_a_busy_out_dir(self):
        os.makedirs(self.out)
        with open(os.path.join(self.out, "x"), "wb") as f:
            f.write(b"x")
        with self.assertRaises(ValueError):
            m.build(self.src, self.out, NEW_RPM, "swapped-key", REPO_KEY)

    def test_refuses_a_source_that_does_not_match_its_sums(self):
        with open(os.path.join(self.src, "evidence", "rpm", PID, "gpg-key.asc"), "ab") as f:
            f.write(b"\n")
        with self.assertRaises(ValueError):
            m.build(self.src, self.out, NEW_RPM, "swapped-key", REPO_KEY)

    def test_refuses_a_path_that_climbs_out(self):
        sums = os.path.join(self.src, "SHA256SUMS")
        with open(sums, "ab") as f:
            f.write(("%s  records/../../x\n" % ("0" * 64)).encode())
        with self.assertRaises(ValueError):
            m.build(self.src, self.out, NEW_RPM, "swapped-key", REPO_KEY)

    def test_command_line(self):
        import io
        from contextlib import redirect_stdout, redirect_stderr
        buf, err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            rc = m.main(["x", self.src, self.out, NEW_RPM, "swapped-key", REPO_KEY])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(buf.getvalue())["key_fingerprint"], REPO_FPR)
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            self.assertEqual(m.main(["x", self.src, self.out, "bad-name", "swapped-key", REPO_KEY]), 2)
            self.assertEqual(m.main(["x"]), 2)


class BadIndex(Base):
    kind = "oci"

    def build(self):
        before = _tree(self.top)
        info = m.build(self.src, self.out, NEW_OCI, "bad-index")
        self.assert_only_out_written(before)
        return info

    def test_changes_only_the_first_images_index_manifest(self):
        info = self.build()
        name = IMG_A.rsplit("/", 1)[1]
        path = "evidence/oci/%s/index-manifest.json" % name
        new = self.read("q/drops/%s/%s" % (NEW_OCI, path))
        self.assertNotEqual(new, self.files[path])
        self.assertEqual(new, self.files[path] + b"\n")
        json.loads(new)  # still valid JSON
        self.assertEqual(info["tampered"], [{"path": path, "sha256": _sha(new),
                                              "source_sha256": _sha(self.files[path])}])
        self.assertEqual(info["tampered_items"], [IMG_A])
        self.assertIsNone(info["key_fingerprint"])
        self.assert_consistent(NEW_OCI, {path, "records/oci/%s--index-manifest.json" % name})
        other = IMG_B.rsplit("/", 1)[1]
        for fname in ("index-manifest.json", "cosign.pub", "cosign-signature.json"):
            self.assertEqual(self.read("q/drops/%s/evidence/oci/%s/%s" % (NEW_OCI, other, fname)),
                             self.files["evidence/oci/%s/%s" % (other, fname)])

    def test_index_maps_are_the_sources_plus_new_evidence_paths(self):
        self.build()
        index = json.loads(self.read("q/drops/%s/index.json" % NEW_OCI))
        src_index = json.loads(_slurp(os.path.join(self.src, "index.json")))
        self.assertEqual(index["drop"], NEW_OCI)
        self.assertEqual(index["files"], {})
        self.assertEqual(index["images"], src_index["images"])
        self.assertEqual(sorted(index["evidence"]), sorted(src_index["evidence"]))
        for path, q in index["evidence"].items():
            self.assertEqual(q, "drops/%s/%s" % (NEW_OCI, path))

    def test_vetting_reads_the_drop_and_finds_the_evidence(self):
        self.build()
        dm = self.drop_map(NEW_OCI)
        self.assertEqual([i.path for i in dm.items], [IMG_A, IMG_B])
        nexus = FakeNexus(os.path.join(self.out, "q"))
        for item in dm.items:
            found = evidence.find(dm, item)
            self.assertEqual(sorted(found), ["cosign-key", "cosign-signature", "index-manifest"])
            loaded = evidence.load(nexus, dm, found)
            self.assertEqual(len(loaded), 3)

    def test_upload_order(self):
        info = self.build()
        put = info["put"]
        self.assertEqual(put[0], "q/drops/%s/SHA256SUMS" % NEW_OCI)
        self.assertEqual(put[-1], "q/drops/%s/index.json" % NEW_OCI)
        self.assertEqual(len(put), 2 + len(self.files))
        self.assertEqual(len(set(put)), len(put))

    def test_bad_arguments(self):
        for args in ((NEW_RPM, "bad-index", None),
                     (NEW_OCI, "bad-index", REPO_KEY),          # bad-index takes no key
                     (SRC_OCI, "bad-index", None)):
            with self.assertRaises(ValueError, msg=str(args)):
                m.build(self.src, self.out, *args)
        self.assertFalse(os.path.exists(self.out))

    def test_refuses_a_source_with_no_evidence(self):
        index = json.loads(_slurp(os.path.join(self.src, "index.json")))
        del index["evidence"]
        with open(os.path.join(self.src, "index.json"), "wb") as f:
            f.write(_jb(index))
        with self.assertRaises(ValueError):
            m.build(self.src, self.out, NEW_OCI, "bad-index")


def _item(path, verdict, code=None, checks=()):
    return {"path": path, "verdict": verdict, "code": code,
            "checks": [{"name": n, "result": r, "code": c, "detail": "d"} for n, r, c in checks]}


def _verdict(items, drop_check="passed"):
    return {"schema": 1, "drop": "x", "drop_check": {"result": drop_check}, "items": items}


class Expect(unittest.TestCase):
    RPM = _verdict([
        _item("content/rpm/p/a.rpm", "passed", None, [("key", "passed", None), ("package-signature", "passed", None)]),
        _item("content/rpm/p/b.rpm", "passed", None, [("key", "passed", None), ("package-signature", "passed", None)]),
        _item("content/rpm/p/repomd.xml", "not-checkable", "NO_VENDOR_SIGNATURE",
              [("key", "passed", None), ("repomd", "not-checkable", "NO_VENDOR_SIGNATURE")]),
        _item("content/raw/q/f.tgz", "passed", None, [("sha256", "passed", None)]),
    ])
    OCI = _verdict([
        _item("content/oci/a--1", "passed", None, [("stored", "passed", None), ("index", "passed", None)]),
        _item("content/oci/b--2", "passed", None, [("stored", "passed", None), ("index", "passed", None)]),
        _item("content/oci/c--3", "rejected", "NOT_PINNED", [("index", "failed", "NOT_PINNED")]),
    ])

    def test_rpm_every_item_with_a_key_check_is_rejected_key_mismatch(self):
        out = m.expect(self.RPM, "rpm")
        self.assertEqual(out["affected"], ["content/rpm/p/a.rpm", "content/rpm/p/b.rpm", "content/rpm/p/repomd.xml"])
        self.assertEqual(out["counts"], {"passed": 1, "rejected": 3, "not-checkable": 0})
        self.assertEqual(out["lines"], [
            "content/raw/q/f.tgz passed - - -",
            "content/rpm/p/a.rpm rejected KEY_MISMATCH key KEY_MISMATCH",
            "content/rpm/p/b.rpm rejected KEY_MISMATCH key KEY_MISMATCH",
            "content/rpm/p/repomd.xml rejected KEY_MISMATCH key KEY_MISMATCH"])

    def test_oci_only_the_tampered_image_changes(self):
        out = m.expect(self.OCI, "oci", ["content/oci/a--1"])
        self.assertEqual(out["counts"], {"passed": 1, "rejected": 2, "not-checkable": 0})
        self.assertEqual(out["lines"], [
            "content/oci/a--1 rejected NOT_PINNED index,catalog-match NOT_PINNED,NOT_IN_CATALOG",
            "content/oci/b--2 passed - - -",
            "content/oci/c--3 rejected NOT_PINNED index NOT_PINNED"])

    def test_refuses_what_would_prove_nothing(self):
        with self.assertRaises(ValueError):
            m.expect(self.OCI, "oci", ["content/oci/c--3"])       # it was rejected already
        with self.assertRaises(ValueError):
            m.expect(self.OCI, "oci", ["content/oci/nope"])
        with self.assertRaises(ValueError):
            m.expect(self.OCI, "oci", [])
        with self.assertRaises(ValueError):
            m.expect(self.RPM, "other")
        with self.assertRaises(ValueError):
            m.expect(_verdict(self.RPM["items"], drop_check="failed"), "rpm")
        with self.assertRaises(ValueError):
            m.expect(_verdict([_item("content/rpm/p/a.rpm", "not-checkable", "NO_EVIDENCE", [("evidence", "not-checkable", "NO_EVIDENCE")])]), "rpm")

    def test_command_line(self):
        import io
        from contextlib import redirect_stdout, redirect_stderr
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "v.json")
        with open(path, "w") as f:
            json.dump(self.OCI, f)
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(m.main(["x", "expect", path, "oci", "content/oci/a--1"]), 0)
        self.assertEqual(json.loads(buf.getvalue())["affected"], ["content/oci/a--1"])
        with redirect_stderr(io.StringIO()):
            self.assertEqual(m.main(["x", "expect", path, "oci"]), 2)


if __name__ == "__main__":
    unittest.main()
