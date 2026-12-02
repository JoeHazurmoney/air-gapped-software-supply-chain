"""Tests for make_vet_test_drop.py. Run in the vet-tools image: run-tests.sh helpers."""
import hashlib
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "seed", "vetting", "bin"))

import drop_map  # noqa: E402
import evidence  # noqa: E402
import make_vet_test_drop as m  # noqa: E402

DROP = "drop-20261125-8123456-raw"
PID = "ansible-community-general"
PIN = "816291784a3369a888119a6a5d00593beec44d919605ac6553b0a54274470beb"
NAME = "community-general-14.0.1.tar.gz"
BYTES = b"not the vendor's file\n"
ACTUAL = hashlib.sha256(BYTES).hexdigest()


def _sha(data):
    return hashlib.sha256(data).hexdigest()


class FakeNexus:
    """quarantine-raw over a built tree: get and head, as vetting's drop_map uses them."""

    def __init__(self, qdir):
        self.qdir = qdir

    def get(self, repo, path):
        assert repo == "quarantine-raw"
        with open(os.path.join(self.qdir, *path.split("/")), "rb") as f:
            return f.read()

    def head(self, repo, path):
        return os.path.isfile(os.path.join(self.qdir, *path.split("/")))


class Helper(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = tmp.name
        self.info = m.build(self.out, DROP, PID, PIN, NAME)
        self.q = os.path.join(self.out, "q")

    def read(self, rel):
        with open(os.path.join(self.out, *rel.split("/")), "rb") as f:
            return f.read()

    def sums(self):
        lines = self.read("q/drops/%s/SHA256SUMS" % DROP).decode().splitlines()
        return {line.split("  ", 1)[1]: line.split("  ", 1)[0] for line in lines}

    def test_tree_paths(self):
        found = set()
        for dirpath, _d, names in os.walk(self.out):
            for n in names:
                found.add(os.path.relpath(os.path.join(dirpath, n), self.out).replace(os.sep, "/"))
        self.assertEqual(found, {
            "q/sha256/%s/%s" % (ACTUAL, NAME),
            "q/drops/%s/SHA256SUMS" % DROP,
            "q/drops/%s/records/raw/%s--%s.json" % (DROP, PID, NAME),
            "q/drops/%s/index.json" % DROP,
            "ledger/drops/%s.json" % DROP})
        self.assertEqual(sorted(self.info["put"]), sorted(p for p in found if p.startswith("q/")))
        self.assertEqual(self.info["put"][-1], "q/drops/%s/index.json" % DROP)

    def test_file_does_not_hash_to_pin(self):
        data = self.read("q/sha256/%s/%s" % (ACTUAL, NAME))
        self.assertEqual(data, BYTES)
        self.assertNotEqual(_sha(data), PIN)
        self.assertEqual(self.info["actual"], ACTUAL)
        self.assertEqual(self.info["file"], NAME)

    def test_sums_lists_record_and_content(self):
        item = "content/raw/%s/%s" % (PID, NAME)
        rec = "records/raw/%s--%s.json" % (PID, NAME)
        sums = self.sums()
        self.assertEqual(sorted(sums), sorted([item, rec]))
        self.assertEqual(sums[item], ACTUAL)
        self.assertEqual(sums[rec], _sha(self.read("q/drops/%s/%s" % (DROP, rec))))
        self.assertEqual(self.read("q/drops/%s/SHA256SUMS" % DROP).decode().splitlines(),
                         sorted(self.read("q/drops/%s/SHA256SUMS" % DROP).decode().splitlines(),
                                key=lambda s: s.split("  ", 1)[1]))

    def test_index_points_at_actual_hash(self):
        index = json.loads(self.read("q/drops/%s/index.json" % DROP))
        self.assertEqual(index["drop"], DROP)
        self.assertEqual(index["files"], {"content/raw/%s/%s" % (PID, NAME): "sha256/%s/%s" % (ACTUAL, NAME)})
        self.assertEqual(index["images"], {})

    def test_ledger_sums_sha256_matches(self):
        led = json.loads(self.read("ledger/drops/%s.json" % DROP))
        self.assertEqual(led["name"], DROP)
        self.assertEqual(led["status"], "loaded")
        self.assertIsNone(led["pipeline_url"])
        self.assertEqual(led["sums_sha256"], _sha(self.read("q/drops/%s/SHA256SUMS" % DROP)))
        self.assertEqual(led["test"], "vetting_checks.yml, made by hand in the enclave")

    def test_record_claims_the_pin(self):
        rec = json.loads(self.read("q/drops/%s/records/raw/%s--%s.json" % (DROP, PID, NAME)))
        self.assertEqual(rec["digest"], "sha256:" + PIN)
        self.assertEqual(rec["ecosystem"], "raw")
        self.assertEqual(rec["product_id"], PID)
        self.assertEqual(rec["drop_path"], "content/raw/%s/%s" % (PID, NAME))

    def test_record_passes_vetting_drop_map(self):
        led = json.loads(self.read("ledger/drops/%s.json" % DROP))
        dm = drop_map.read_drop(FakeNexus(self.q), DROP, led["sums_sha256"])
        self.assertEqual(len(dm.items), 1)
        item = dm.items[0]
        self.assertEqual((item.kind, item.product_id), ("file", PID))
        self.assertEqual(item.sha256, ACTUAL)
        self.assertEqual(item.qpath, "sha256/%s/%s" % (ACTUAL, NAME))

    def test_bad_arguments(self):
        with self.assertRaises(ValueError):
            m.build(self.out, "not-a-drop", PID, PIN, NAME)
        with self.assertRaises(ValueError):
            m.build(self.out, DROP, PID, "abc", NAME)
        with self.assertRaises(ValueError):
            m.build(self.out, DROP, PID, PIN, "../x")
        with self.assertRaises(ValueError):
            m.build(self.out, DROP, PID, ACTUAL, NAME)  # the pin must differ from the bytes


EICAR_SHA = "275a021bbfb6489e54d471899f7db9d1663fc695ec2fe2a2c4538aabf651fd0f"


@unittest.skipIf(sys.platform == "win32", "writes the EICAR test file; run on the PXE VM")
class Eicar(unittest.TestCase):
    """The --eicar mode. These tests run on the PXE VM only (run-tests.sh helpers): they build
    the 68-byte test file in memory and write it under a temp folder. Never run them on Windows."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = tmp.name

    def read(self, rel):
        with open(os.path.join(self.out, *rel.split("/")), "rb") as f:
            return f.read()

    def test_eicar_bytes_is_the_standard_file(self):
        data = m.eicar_bytes()
        self.assertIsInstance(data, bytes)
        self.assertEqual(len(data), 68)
        self.assertEqual(_sha(data), EICAR_SHA)

    def test_eicar_drop_record_claims_the_real_hash(self):
        info = m.build(self.out, DROP, "grype-db", PIN, eicar=True)
        self.assertEqual(info["actual"], EICAR_SHA)
        self.assertEqual(info["file"], "vetting-s2-eicar.txt")
        rec = json.loads(self.read("q/drops/%s/records/raw/grype-db--vetting-s2-eicar.txt.json" % DROP))
        self.assertEqual(rec["digest"], "sha256:" + EICAR_SHA)  # the pin is not the test; the scan is
        self.assertEqual(rec["product_id"], "grype-db")
        self.assertEqual(rec["drop_path"], "content/raw/grype-db/vetting-s2-eicar.txt")
        self.assertEqual(_sha(self.read("q/sha256/%s/vetting-s2-eicar.txt" % EICAR_SHA)), EICAR_SHA)
        index = json.loads(self.read("q/drops/%s/index.json" % DROP))
        self.assertEqual(index["files"], {"content/raw/grype-db/vetting-s2-eicar.txt":
                                          "sha256/%s/vetting-s2-eicar.txt" % EICAR_SHA})
        led = json.loads(self.read("ledger/drops/%s.json" % DROP))
        self.assertEqual(led["total_size"], 68)
        self.assertEqual(led["sums_sha256"], _sha(self.read("q/drops/%s/SHA256SUMS" % DROP)))

    def test_eicar_ignores_the_pin(self):
        info = m.build(self.out, DROP, "grype-db", EICAR_SHA, eicar=True)  # equal to the bytes: fine
        self.assertEqual(info["actual"], EICAR_SHA)

    def test_eicar_needs_grype_db(self):
        with self.assertRaises(ValueError):
            m.build(self.out, DROP, PID, PIN, eicar=True)

    def test_eicar_drop_passes_vetting_drop_map(self):
        m.build(self.out, DROP, "grype-db", PIN, eicar=True)
        led = json.loads(self.read("ledger/drops/%s.json" % DROP))
        dm = drop_map.read_drop(FakeNexus(os.path.join(self.out, "q")), DROP, led["sums_sha256"])
        self.assertEqual([(i.kind, i.product_id, i.sha256) for i in dm.items],
                         [("file", "grype-db", EICAR_SHA)])

    def test_main_takes_the_flag(self):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = m.main(["x", "--eicar", self.out, DROP, "grype-db", PIN])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(buf.getvalue())["actual"], EICAR_SHA)

    def test_source_never_holds_the_eicar_string(self):
        data = m.eicar_bytes()
        for path in (m.__file__, __file__):
            with open(path, "rb") as f:
                self.assertNotIn(data, f.read(), path)
        text = data.decode("ascii")
        with open(m.__file__, encoding="utf-8") as f:
            source = f.read()
        # No long piece of it is in the source either; the pieces are stored reversed.
        for i in range(0, len(text) - 10):
            self.assertNotIn(text[i:i + 12], source)


EX_DROP = "drop-20261125-4123456-raw"
RAW_PID = "ansible-community-general"
RAW_PIN = "816291784a3369a888119a6a5d00593beec44d919605ac6553b0a54274470beb"
RAW_FILE = "community-general-14.0.1.tar.gz"
RPM_PID = "almalinux-10-baseos"
RPM_SHA = "ab" * 32
RPM_FILE = "libfoo-1.2-3.el10.x86_64.rpm"
RPM_NEVRA = "libfoo-1:1.2-3.el10.x86_64"
KEY_FILE = os.path.join(HERE, "..", "..", "..", "seed", "vetting", "tests", "fixtures", "rpmkeys", "alma-key.asc")
EXTRA_BYTES = m.EXTRA_BYTES
EXTRA_SHA = hashlib.sha256(EXTRA_BYTES).hexdigest()


class Extra(unittest.TestCase):
    """The --extra mode: three items, two of them real files that are already in quarantine."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.out = os.path.join(self.root, "a")
        self.info = m.build_extra(self.out, EX_DROP, RAW_PID, RAW_PIN, RAW_FILE, RPM_PID, RPM_SHA, RPM_FILE,
                                  RPM_NEVRA, KEY_FILE)
        with open(KEY_FILE, "rb") as f:
            self.key = f.read()

    def read(self, rel):
        with open(os.path.join(self.out, *rel.split("/")), "rb") as f:
            return f.read()

    def drop_map(self):
        led = json.loads(self.read("ledger/drops/%s.json" % EX_DROP))
        return drop_map.read_drop(FakeNexus(os.path.join(self.out, "q")), EX_DROP, led["sums_sha256"])

    def test_extra_mode_writes_three_items(self):
        dm = self.drop_map()
        self.assertEqual([(i.path, i.kind, i.product_id, i.sha256) for i in dm.items], [
            ("content/raw/%s/%s" % (RAW_PID, RAW_FILE), "file", RAW_PID, RAW_PIN),
            ("content/raw/not-in-catalog-test/extra.txt", "file", "not-in-catalog-test", EXTRA_SHA),
            ("content/rpm/%s/%s" % (RPM_PID, RPM_FILE), "file", RPM_PID, RPM_SHA)])
        self.assertEqual([i.qpath for i in dm.items], [
            "sha256/%s/%s" % (RAW_PIN, RAW_FILE), "sha256/%s/extra.txt" % EXTRA_SHA,
            "sha256/%s/%s" % (RPM_SHA, RPM_FILE)])

    def test_extra_mode_reuses_quarantine_paths(self):
        put = self.info["put"]
        self.assertEqual(self.info["reuse"], ["sha256/%s/%s" % (RAW_PIN, RAW_FILE),
                                              "sha256/%s/%s" % (RPM_SHA, RPM_FILE)])
        for rel in self.info["reuse"]:
            self.assertNotIn("q/" + rel, put)
            self.assertFalse(os.path.exists(os.path.join(self.out, "q", *rel.split("/"))))
        self.assertIn("q/sha256/%s/extra.txt" % EXTRA_SHA, put)
        found = set()
        for dirpath, _d, names in os.walk(os.path.join(self.out, "q")):
            for n in names:
                found.add(os.path.relpath(os.path.join(dirpath, n), self.out).replace(os.sep, "/"))
        self.assertEqual(sorted(put), sorted(found))  # everything built is put; nothing else is
        self.assertEqual(put[-1], "q/drops/%s/index.json" % EX_DROP)
        self.assertEqual(self.info["put"].index("q/drops/%s/SHA256SUMS" % EX_DROP),
                         len([p for p in put if p.startswith("q/sha256/")]))

    def test_extra_records_say_what_the_drop_claims(self):
        base = "q/drops/%s/records/" % EX_DROP
        raw = json.loads(self.read(base + "raw/%s--%s.json" % (RAW_PID, RAW_FILE)))
        self.assertEqual((raw["ecosystem"], raw["product_id"], raw["digest"]), ("raw", RAW_PID, "sha256:" + RAW_PIN))
        extra = json.loads(self.read(base + "raw/not-in-catalog-test--extra.txt.json"))
        self.assertEqual((extra["ecosystem"], extra["product_id"], extra["digest"]),
                         ("raw", "not-in-catalog-test", "sha256:" + EXTRA_SHA))
        rpm = json.loads(self.read(base + "rpm/%s--%s.json" % (RPM_PID, RPM_FILE)))
        self.assertEqual((rpm["ecosystem"], rpm["product_id"], rpm["nevra"], rpm["digest"]),
                         ("rpm", RPM_PID, RPM_NEVRA, "sha256:" + RPM_SHA))
        self.assertEqual(rpm["drop_path"], "content/rpm/%s/%s" % (RPM_PID, RPM_FILE))

    def test_extra_drop_finds_the_key_as_evidence(self):
        dm = self.drop_map()
        rpm = dm.items[2]
        found = evidence.find(dm, rpm)
        self.assertEqual(found, {"gpg-key": "drops/%s/evidence/rpm/%s/gpg-key.asc" % (EX_DROP, RPM_PID)})
        self.assertEqual(evidence.load(FakeNexus(os.path.join(self.out, "q")), dm, found), {"gpg-key": self.key})
        for item in dm.items[:2]:
            self.assertEqual(evidence.find(dm, item), {})

    def test_extra_ledger_record(self):
        led = json.loads(self.read("ledger/drops/%s.json" % EX_DROP))
        self.assertEqual((led["name"], led["status"]), (EX_DROP, "loaded"))
        self.assertEqual(led["sums_sha256"], _sha(self.read("q/drops/%s/SHA256SUMS" % EX_DROP)))
        self.assertEqual(led["test"], m.TEST_NOTE)

    def test_extra_bad_arguments(self):
        good = [os.path.join(self.root, "b"), EX_DROP, RAW_PID, RAW_PIN, RAW_FILE, RPM_PID, RPM_SHA, RPM_FILE,
                RPM_NEVRA, KEY_FILE]
        for i, bad in ((1, "not-a-drop"), (1, "drop-20261125-4123456-catalog"), (2, "Bad Pid"), (3, "abc"),
                       (4, "../x"), (5, "Bad Pid"), (6, "abc"), (7, "a/b.rpm"), (8, "has space"),
                       (9, os.path.join(self.root, "nope.asc"))):
            args = list(good)
            args[i] = bad
            with self.assertRaises(ValueError, msg=str(bad)):
                m.build_extra(*args)

    def test_extra_refuses_a_key_that_is_not_a_public_key(self):
        path = os.path.join(self.root, "not-a-key.asc")
        with open(path, "wb") as f:
            f.write(b"-----BEGIN PGP PRIVATE KEY BLOCK-----\nabc\n")
        with self.assertRaises(ValueError):
            m.build_extra(os.path.join(self.root, "b"), EX_DROP, RAW_PID, RAW_PIN, RAW_FILE, RPM_PID, RPM_SHA, RPM_FILE,
                          RPM_NEVRA, path)

    def test_main_takes_the_flag(self):
        import contextlib
        import io
        out = os.path.join(self.root, "b")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = m.main(["x", "--extra", out, EX_DROP, RAW_PID, RAW_PIN, RAW_FILE, RPM_PID, RPM_SHA, RPM_FILE,
                         RPM_NEVRA, KEY_FILE])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(buf.getvalue()), self.info_for(out))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(m.main(["x", "--extra", out, EX_DROP]), 2)
            self.assertEqual(m.main(["x", "--extra", "--eicar", out]), 2)

    def info_for(self, out):
        return {"put": self.info["put"], "reuse": self.info["reuse"]}


if __name__ == "__main__":
    unittest.main()
