"""Tests for bin/ledger.py (story P1-F2-S8).

    python3 -m unittest discover -s tests -v       # in the acquire project

The push tests use a local bare repository, so they need git. The clone is patched with a
local folder where a test only needs the files.
"""
import base64
import contextlib
import copy
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import ledger as lg  # noqa: E402

SHA = "d" * 64
COMMIT = "c" * 40
DIGEST1 = "sha256:" + "1" * 64
DIGEST2 = "sha256:" + "2" * 64


def oci_entry(platforms=("linux/arm64", "linux/amd64")):
    return {"id": "img", "ecosystem": "oci", "source": {
        "images": ["docker.io/a/b:1.0@" + DIGEST1, "quay.io/c/d@" + DIGEST2],
        "platforms": list(platforms)}}


def rpm_entry():
    return {"id": "gitlab-ee-rpm", "ecosystem": "rpm", "source": {
        "repo_url": "https://example.com/el/10/", "packages": ["foo-1-1.el10.x86_64", "bar-2-1.el10.noarch"]}}


def repo_entry(pid="snap"):
    return {"id": pid, "ecosystem": "rpm", "source": {
        "repo_url": "https://example.com/el/10/", "whole_repo": True}}


def raw_entry():
    return {"id": "syft", "ecosystem": "raw", "source": {"url": "https://example.com/syft.tgz"},
            "verification": {"method": "sha256", "sha256": SHA}}


def feed_entry():
    return {"id": "clamav-db", "ecosystem": "raw", "source": {"feed": "clamav-cvd", "files": ["main.cvd"]},
            "verification": {"method": "vendor-signature"}}


def ocp_entry():
    return {"id": "ocp-release", "ecosystem": "ocp",
            "source": {"version": "4.20", "arch": "amd64"}, "verification": {"method": "gpg", "fp": "AB"}}


def record(drop="drop-20261124-5-rpm", eco="rpm", pins=None, **kw):
    pins = [{"id": "gitlab-ee-rpm", "key": "rpm:u:n", "sha256": SHA}] if pins is None else pins
    return lg.make_record(drop, eco, 5, COMMIT, "2026-11-24T02:00:00Z", False, pins,
                          kw.get("feeds"))


class PinKeys(unittest.TestCase):
    def test_pin_keys_oci(self):
        keys = lg.pin_keys(oci_entry())
        self.assertEqual([k["key"] for k in keys], [
            "oci:docker.io/a/b@%s:linux/amd64,linux/arm64" % DIGEST1,
            "oci:quay.io/c/d@%s:linux/amd64,linux/arm64" % DIGEST2])
        self.assertEqual(keys[0]["item"], "docker.io/a/b:1.0@" + DIGEST1)
        self.assertEqual(keys[0]["id"], "img")
        other = lg.pin_keys(oci_entry(platforms=("linux/amd64",)))
        self.assertNotEqual(keys[0]["key"], other[0]["key"])

    def test_pin_keys_oci_default_platform(self):
        e = oci_entry()
        del e["source"]["platforms"]
        self.assertTrue(lg.pin_keys(e)[0]["key"].endswith(":linux/amd64"))

    def test_pin_keys_rpm(self):
        keys = lg.pin_keys(rpm_entry())
        self.assertEqual([k["key"] for k in keys], [
            "rpm:https://example.com/el/10/:foo-1-1.el10.x86_64",
            "rpm:https://example.com/el/10/:bar-2-1.el10.noarch"])
        self.assertEqual(keys[1]["item"], "bar-2-1.el10.noarch")

    def test_pin_keys_whole_repo_is_empty(self):
        # The keys are known only after primary.xml is read, so the entry has none up front.
        self.assertEqual(lg.pin_keys(repo_entry()), [])
        self.assertTrue(lg.is_whole_repo(repo_entry()))

    def test_is_whole_repo_rule(self):
        self.assertFalse(lg.is_whole_repo(rpm_entry()))
        self.assertFalse(lg.is_whole_repo(raw_entry()))
        no_flag = repo_entry()
        no_flag["source"]["whole_repo"] = False
        self.assertFalse(lg.is_whole_repo(no_flag))
        text = repo_entry()
        text["source"]["whole_repo"] = "true"   # a real bool only
        self.assertFalse(lg.is_whole_repo(text))
        self.assertFalse(lg.is_whole_repo({"id": "x", "ecosystem": "rpm", "source": None}))
        self.assertFalse(lg.is_whole_repo({"id": "x", "ecosystem": "rpm", "source": "whole_repo"}))
        oci = repo_entry()
        oci["ecosystem"] = "oci"
        self.assertFalse(lg.is_whole_repo(oci))

    def test_repo_pin_key_format(self):
        self.assertEqual(lg.REPO_PREFIX, "rpm-repo:")
        self.assertEqual(lg.repo_key_prefix("snap"), "rpm-repo:snap:")
        self.assertEqual(lg.repo_pin_key("snap", "jq-1.7.1-13.el10.x86_64"), "rpm-repo:snap:jq-1.7.1-13.el10.x86_64")
        self.assertEqual(lg.repo_pin_key("snap", "1:bind-9.18-1.el10.x86_64"), "rpm-repo:snap:1:bind-9.18-1.el10.x86_64")

    def test_pin_keys_raw_and_feed(self):
        keys = lg.pin_keys(raw_entry())
        self.assertEqual(keys, [{"id": "syft", "key": "raw:https://example.com/syft.tgz:" + SHA,
                                 "item": "https://example.com/syft.tgz"}])
        self.assertEqual(lg.pin_keys(feed_entry()), [])

    def test_ocp_pin_hash_covers_whole_source(self):
        e = ocp_entry()
        h = lg.ocp_pin_hash(e)
        self.assertRegex(h, "^[0-9a-f]{64}$")
        self.assertEqual(lg.pin_keys(e), [{"id": "ocp-release", "key": "ocp:" + h, "item": None}])
        for change in (lambda x: x["source"].__setitem__("x", 1),
                       lambda x: x["source"].__setitem__("version", "4.21"),
                       lambda x: x["verification"].__setitem__("fp", "CD")):
            e2 = copy.deepcopy(e)
            change(e2)
            self.assertNotEqual(lg.ocp_pin_hash(e2), h)
        reordered = {"verification": {"fp": "AB", "method": "gpg"},
                     "source": {"arch": "amd64", "version": "4.20"}}
        self.assertEqual(lg.ocp_pin_hash(reordered), h)


class Records(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def put(self, name, text):
        os.makedirs(os.path.join(self.tmp, "sent"), exist_ok=True)
        with open(os.path.join(self.tmp, "sent", name), "w") as f:
            f.write(text)

    def test_catalog_drop_record(self):
        good = record("drop-20261125-90-catalog", "catalog", pins=[{"id": "dmz-catalog", "key": "catalog:" + "a" * 40}])
        lg.check_record(good)
        self.assertEqual((lg.CATALOG_ID, lg.CATALOG_PREFIX), ("dmz-catalog", "catalog:"))
        for key in ("catalog:xyz", "catalog:" + "A" * 40, "catalog:" + "a" * 41, "oci:x"):
            with self.assertRaises(lg.LedgerError) as cm:
                record("drop-20261125-90-catalog", "catalog", pins=[{"id": "dmz-catalog", "key": key}])
            self.assertEqual(cm.exception.code, "LEDGER_INVALID", key)

    def test_record_repo_pin_needs_sha256(self):
        key = lg.repo_pin_key("snap", "jq-1.7.1-13.el10.x86_64")
        for pin in ({"id": "snap", "key": key}, {"id": "snap", "key": key, "sha256": "abc"},
                    {"id": "snap", "key": key, "sha256": "D" * 64}):
            with self.assertRaises(lg.LedgerError) as cm:
                record(pins=[pin])
            self.assertEqual(cm.exception.code, "LEDGER_INVALID", pin)
        record(pins=[{"id": "snap", "key": key, "sha256": SHA}])

    def test_read_sent_empty_and_missing(self):
        self.assertEqual(lg.read_sent(self.tmp), {})
        os.makedirs(os.path.join(self.tmp, "sent"))
        self.assertEqual(lg.read_sent(self.tmp), {})

    def test_read_sent_good(self):
        r = record()
        self.put(r["drop"] + ".json", json.dumps(r))
        self.assertEqual(lg.read_sent(self.tmp), {"rpm:u:n": "drop-20261124-5-rpm"})

    def put_catalog(self, drop, tree):
        r = record(drop, "catalog", pins=[{"id": "dmz-catalog", "key": "catalog:" + tree * 40}])
        self.put(drop + ".json", json.dumps(r))

    def test_read_sent_catalog_revert_crosses_again(self):
        self.put_catalog("drop-20261125-10-catalog", "a")   # T1
        self.put_catalog("drop-20261125-11-catalog", "b")   # T2
        sent = lg.read_sent(self.tmp)
        self.assertNotIn("catalog:" + "a" * 40, sent)   # a revert to T1 is not "already sent"
        self.assertEqual(sent["catalog:" + "b" * 40], "drop-20261125-11-catalog")

    def test_read_sent_catalog_same_tree_again_skips(self):
        self.put_catalog("drop-20261125-10-catalog", "a")
        self.assertEqual(lg.read_sent(self.tmp), {"catalog:" + "a" * 40: "drop-20261125-10-catalog"})

    def test_read_sent_catalog_newest_is_numeric_not_text_order(self):
        self.put_catalog("drop-20261125-99-catalog", "a")
        self.put_catalog("drop-20261125-100-catalog", "b")   # "-100" sorts before "-99" as text
        self.assertEqual(list(lg.read_sent(self.tmp)), ["catalog:" + "b" * 40])
        self.put_catalog("drop-20261126-3-catalog", "c")   # a later date wins over a bigger number
        self.assertEqual(list(lg.read_sent(self.tmp)), ["catalog:" + "c" * 40])

    def test_read_sent_other_kinds_stay_sent_for_good(self):
        self.put_catalog("drop-20261125-10-catalog", "a")
        self.put_catalog("drop-20261125-11-catalog", "b")
        r = record()
        self.put(r["drop"] + ".json", json.dumps(r))
        self.assertIn("rpm:u:n", lg.read_sent(self.tmp))

    def test_read_sent_invalid(self):
        good = record()
        no_pins = dict(good)
        del no_pins["pins"]
        for name, text in (("drop-20261124-5-rpm.json", "{not json"),
                           ("drop-20261124-5-rpm.json", json.dumps(no_pins)),
                           ("drop-20261124-9-rpm.json", json.dumps(good))):
            shutil.rmtree(os.path.join(self.tmp, "sent"), True)
            self.put(name, text)
            with self.assertRaises(lg.LedgerError) as cm:
                lg.read_sent(self.tmp)
            self.assertEqual(cm.exception.code, "LEDGER_INVALID")

    def test_read_sent_foreign_entries(self):
        self.put("notes.txt", "hi")
        with self.assertRaises(lg.LedgerError) as cm:
            lg.read_sent(self.tmp)
        self.assertEqual(cm.exception.code, "LEDGER_INVALID")
        os.remove(os.path.join(self.tmp, "sent", "notes.txt"))
        os.makedirs(os.path.join(self.tmp, "sent", "x.json"))
        with self.assertRaises(lg.LedgerError) as cm:
            lg.read_sent(self.tmp)
        self.assertEqual(cm.exception.code, "LEDGER_INVALID")

    def test_make_record_shape(self):
        r = record()
        lg.check_record(r)
        self.assertNotIn("feeds", r)
        self.assertIs(type(r["pipeline_iid"]), int)
        f = lg.make_record("drop-20261124-5-feed", "feed", "5", COMMIT, "2026-11-24T02:00:00Z", True, [],
                           [{"id": "clamav-db", "file": "main.cvd", "sha256": SHA}])
        self.assertEqual(f["pipeline_iid"], 5)
        self.assertEqual(f["feeds"][0]["file"], "main.cvd")
        self.assertTrue(f["resend"])
        with self.assertRaises(lg.LedgerError):
            lg.make_record("drop-20261124-5-rpm", "rpm", 5, "short", "2026-11-24T02:00:00Z", False, [], None)
        with self.assertRaises(lg.LedgerError):   # an rpm pin carries its sha256
            record(pins=[{"id": "x", "key": "rpm:u:n"}])


class ReadCommand(unittest.TestCase):
    ENV = {"CI_SERVER_HOST": "h", "CI_PROJECT_PATH": "g/p", "CI_JOB_TOKEN": "tok"}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cat = os.path.join(self.tmp, "entries")
        os.makedirs(self.cat)
        import yaml
        for e in (rpm_entry(), oci_entry(), raw_entry(), feed_entry()):
            with open(os.path.join(self.cat, e["id"] + ".yaml"), "w") as f:
                yaml.safe_dump(e, f)
        with open(os.path.join(self.cat, "empty.yaml"), "w") as f:
            f.write("# only a comment\n")
        self.ledger_dir = os.path.join(self.tmp, "ledger")
        os.makedirs(os.path.join(self.ledger_dir, "sent"))
        keys = [k["key"] for e in (rpm_entry(), raw_entry()) for k in lg.pin_keys(e)]
        pins = [{"id": "x", "key": k, "sha256": SHA} for k in keys]
        r = record(pins=pins)
        with open(os.path.join(self.ledger_dir, "sent", r["drop"] + ".json"), "w") as f:
            json.dump(r, f)
        self.out = os.path.join(self.tmp, "sent.json")
        self.cloned = []

    def run_read(self, *extra):
        def fake_clone(led):
            self.cloned.append(led.remote_url)
            shutil.copytree(self.ledger_dir, led.workdir)
        out = io.StringIO()
        with mock.patch.object(lg.GitLedger, "clone", fake_clone), contextlib.redirect_stdout(out):
            rc = lg.main(["read", "--catalog", self.cat, "--out", self.out, *extra], env=self.ENV)
        return rc, out.getvalue()

    def sent(self):
        with open(self.out) as f:
            return json.load(f)["sent"]

    def test_read_all_sent(self):
        rc, _ = self.run_read()
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.sent()), 3)
        self.assertEqual(self.cloned, ["https://h/g/p.git"])

    def test_read_resend(self):
        rc, _ = self.run_read("--resend", "gitlab-ee-rpm")
        self.assertEqual(rc, 0)
        self.assertEqual(list(self.sent()), ["raw:https://example.com/syft.tgz:" + SHA])
        rc, _ = self.run_read("--resend", " syft , gitlab-ee-rpm ")
        self.assertEqual(self.sent(), {})
        rc, _ = self.run_read("--resend", "all")
        self.assertEqual((rc, self.sent()), (0, {}))
        rc, _ = self.run_read("--resend", "")
        self.assertEqual(len(self.sent()), 3)

    def test_read_resend_dmz_catalog(self):
        ck = "catalog:" + "a" * 40
        r = record(drop="drop-20261124-6-catalog", eco="catalog", pins=[{"id": "dmz-catalog", "key": ck}])
        with open(os.path.join(self.ledger_dir, "sent", r["drop"] + ".json"), "w") as f:
            json.dump(r, f)
        self.assertEqual(len(self.sent()) if self.run_read()[0] == 0 else -1, 4)
        self.assertIn(ck, self.sent())
        rc, _ = self.run_read("--resend", "dmz-catalog")
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.sent()), 3)
        self.assertNotIn(ck, self.sent())
        rc, _ = self.run_read("--resend", "dmz-catalog,syft")
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.sent()), 2)   # the two rpm keys stay
        self.assertTrue(all(k.startswith("rpm:") for k in self.sent()))
        rc, out = self.run_read("--resend", "dmz-catlog")
        self.assertEqual(rc, 1)
        self.assertIn("ERROR RESEND_UNKNOWN dmz-catlog", out)

    def put_repo_ledger(self):
        """Two whole-repo entries in the catalog, and a ledger with three jq keys and nothing else."""
        import yaml
        for pid in ("snap", "snap2"):
            with open(os.path.join(self.cat, pid + ".yaml"), "w") as f:
                yaml.safe_dump(repo_entry(pid), f)
        for name in os.listdir(os.path.join(self.ledger_dir, "sent")):
            os.remove(os.path.join(self.ledger_dir, "sent", name))
        nevra = "jq-1.7.1-13.el10.x86_64"
        keys = ["rpm:%s:%s" % (rpm_entry()["source"]["repo_url"], nevra),
                lg.repo_pin_key("snap", nevra), lg.repo_pin_key("snap2", nevra)]
        r = record(pins=[{"id": "x", "key": k, "sha256": SHA} for k in keys])
        with open(os.path.join(self.ledger_dir, "sent", r["drop"] + ".json"), "w") as f:
            json.dump(r, f)
        return keys

    def test_read_resend_whole_repo_clears_only_its_keys(self):
        subset, snap, snap2 = self.put_repo_ledger()
        rc, _ = self.run_read("--resend", "snap")
        self.assertEqual(rc, 0)
        # The subset entry on the same URL stays, and so does `snap2`, whose ID starts the same way.
        self.assertEqual(sorted(self.sent()), sorted([subset, snap2]))
        rc, _ = self.run_read("--resend", "snap2")
        self.assertEqual(sorted(self.sent()), sorted([subset, snap]))

    def test_read_resend_all_clears_repo_keys_too(self):
        self.put_repo_ledger()
        rc, _ = self.run_read("--resend", "all")
        self.assertEqual((rc, self.sent()), (0, {}))

    def test_resend_prefixes(self):
        entries = [rpm_entry(), repo_entry("snap"), repo_entry("snap2"), raw_entry()]
        self.assertEqual(lg._resend_prefixes("snap", entries), ("rpm-repo:snap:",))
        self.assertEqual(lg._resend_prefixes(" snap , syft ", entries), ("rpm-repo:snap:",))
        self.assertEqual(lg._resend_prefixes("gitlab-ee-rpm", entries), ())
        self.assertEqual(lg._resend_prefixes("", entries), ())
        self.assertEqual(sorted(lg._resend_prefixes("all", entries)), ["rpm-repo:snap2:", "rpm-repo:snap:"])

    def test_read_resend_unknown_before_clone(self):
        self.cloned.clear()
        rc, out = self.run_read("--resend", "nope")
        self.assertEqual(rc, 1)
        self.assertIn("ERROR RESEND_UNKNOWN nope", out)
        self.assertEqual(self.cloned, [])

    def test_read_ignore_clones_nothing(self):
        rc, _ = self.run_read("--ignore")
        self.assertEqual((rc, self.sent(), self.cloned), (0, {}, []))

    def test_read_invalid_ledger(self):
        with open(os.path.join(self.ledger_dir, "sent", "drop-20261124-7-rpm.json"), "w") as f:
            f.write("nope")
        rc, out = self.run_read()
        self.assertEqual(rc, 1)
        self.assertIn("ERROR LEDGER_INVALID", out)


def git(*args, cwd=None):
    subprocess.run(["git", *args], cwd=cwd, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


GIT = shutil.which("git")


# CI and the job image both have git (#65). The skip is for a machine without it.
@unittest.skipIf(GIT is None, "git is not installed here")
class GitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bare = os.path.join(self.tmp, "remote.git")
        git("init", "--bare", "-b", "sent", self.bare)
        seed = os.path.join(self.tmp, "seed")
        git("clone", "--quiet", self.bare, seed)
        git("checkout", "-b", "sent", cwd=seed)
        with open(os.path.join(seed, "README"), "w") as f:
            f.write("ledger\n")
        git("add", "-A", cwd=seed)
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "init", cwd=seed)
        git("push", "origin", "sent", cwd=seed)

    def ledger(self, name, **kw):
        return lg.GitLedger(os.path.join(self.tmp, name), self.bare, "tok", None, **kw)

    def test_push_retries_non_fast_forward(self):
        a, b = self.ledger("a"), self.ledger("b")
        a.clone()
        b.clone()
        a.write(record("drop-20261124-5-rpm"))
        b.write(record("drop-20261124-5-oci", eco="oci", pins=[{"id": "i", "key": "oci:x"}]))
        a.commit_push("sent: a")
        b.commit_push("sent: b")   # the remote moved on: fetch, rebase, push again
        check = self.ledger("check")
        check.clone()
        self.assertEqual(sorted(os.listdir(os.path.join(check.workdir, "sent"))),
                         ["drop-20261124-5-oci.json", "drop-20261124-5-rpm.json"])
        log = subprocess.run(["git", "log", "-1", "--format=%an"], cwd=check.workdir,
                             stdout=subprocess.PIPE, text=True).stdout.strip()
        self.assertEqual(log, "acquire-bot")

    def test_written_file_format(self):
        a = self.ledger("a")
        a.clone()
        path = a.write(record())
        with open(path, newline="") as f:
            text = f.read()
        self.assertTrue(text.endswith("}\n"))
        self.assertNotIn("\r", text)
        self.assertEqual(json.loads(text)["drop"], "drop-20261124-5-rpm")
        self.assertLess(text.index('"catalog_commit"'), text.index('"drop"'))   # sorted keys

    def test_token_redacted(self):
        token = "glcbt-SECRET-123"
        url = "https://gitlab-ci-token:%s@10.77.0.121/supply-chain/acquire.git/" % token
        script = os.path.join(self.tmp, "fakegit")
        with open(script, "w", newline="\n") as f:
            f.write("#!/bin/sh\n"
                    "echo 'remote: You are not allowed to push code to this project.'\n"
                    "echo \"fatal: unable to access '%s': The requested URL returned error: 403\"\n"
                    "exit 128\n" % url)
        os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)
        led = lg.GitLedger(os.path.join(self.tmp, "w"), "https://10.77.0.121/x.git", token, None, git=script)
        with self.assertRaises(lg.LedgerError) as cm:
            led.clone()
        text = str(cm.exception)
        self.assertNotIn(token, text)
        self.assertIn("***", text)
        self.assertIn("403", text)

    def test_token_only_in_environment(self):
        led = self.ledger("a")
        led.token = "tok"
        env = led._env()
        want = "Authorization: Basic " + base64.b64encode(b"gitlab-ci-token:tok").decode()
        self.assertIn(want, env.values())
        self.assertNotIn("tok", led.remote_url)


class WriteCommand(unittest.TestCase):
    def test_write_command(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        part = os.path.join(tmp, "part-rpm.json")
        pins = os.path.join(tmp, "pins-rpm.json")
        with open(part, "w") as f:
            json.dump({"drop": "drop-20261124-5-rpm", "eco": "rpm", "files": []}, f)
        with open(pins, "w") as f:
            json.dump({"eco": "rpm", "pins": [{"id": "gitlab-ee-rpm", "key": "rpm:u:n", "sha256": SHA}]}, f)
        env = {"CI_SERVER_HOST": "h", "CI_PROJECT_PATH": "g/p", "CI_JOB_TOKEN": "tok", "CI_PIPELINE_IID": "5"}
        seen = {}

        def fake_clone(led):
            os.makedirs(led.workdir)

        def fake_push(led, message, tries=5):
            seen["files"] = os.listdir(os.path.join(led.workdir, "sent"))
            with open(os.path.join(led.workdir, "sent", seen["files"][0])) as f:
                seen["rec"] = json.load(f)

        out = io.StringIO()
        with mock.patch.object(lg.GitLedger, "clone", fake_clone), \
                mock.patch.object(lg.GitLedger, "commit_push", fake_push), contextlib.redirect_stdout(out):
            rc = lg.main(["write", "--part", part, "--pins", pins, "--resend", "syft",
                          "--catalog-commit", COMMIT], env=env)
        self.assertEqual(rc, 0, out.getvalue())
        self.assertEqual(seen["files"], ["drop-20261124-5-rpm.json"])
        self.assertEqual((seen["rec"]["pipeline_iid"], seen["rec"]["resend"]), (5, True))
        with contextlib.redirect_stdout(out):
            rc = lg.main(["write", "--part", part, "--pins", pins, "--catalog-commit", "abc"], env=env)
        self.assertEqual(rc, 1)

    def run_write(self, part, pins):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        paths = []
        for name, data in (("part.json", part), ("pins.json", pins)):
            paths.append(os.path.join(tmp, name))
            with open(paths[-1], "w") as f:
                json.dump(data, f)
        env = {"CI_SERVER_HOST": "h", "CI_PROJECT_PATH": "g/p", "CI_JOB_TOKEN": "tok", "CI_PIPELINE_IID": "5"}
        seen = {}

        def fake_clone(led):
            os.makedirs(led.workdir)

        def fake_push(led, message, tries=5):
            d = os.path.join(led.workdir, "sent")
            with open(os.path.join(d, os.listdir(d)[0])) as f:
                seen["rec"] = json.load(f)

        out = io.StringIO()
        with mock.patch.object(lg.GitLedger, "clone", fake_clone),                 mock.patch.object(lg.GitLedger, "commit_push", fake_push), contextlib.redirect_stdout(out):
            rc = lg.main(["write", "--part", paths[0], "--pins", paths[1], "--catalog-commit", COMMIT], env=env)
        return rc, out.getvalue(), seen

    def test_write_bad_inputs(self):
        part = {"drop": "drop-20261124-5-rpm", "eco": "rpm", "files": []}
        pin = {"id": "a", "key": "rpm:u:n", "sha256": SHA}
        cases = [
            (part, "text", "BAD_PINS"), (part, 7, "BAD_PINS"), (part, [pin], "BAD_PINS"),
            (part, {"eco": "rpm"}, "BAD_PINS"),
            (part, {"eco": "oci", "pins": []}, "BAD_PINS"),
            (part, {"eco": "rpm", "pins": [pin], "feeds": [{"id": "f", "file": "a", "sha256": SHA}]}, "BAD_PINS"),
            ({"eco": "rpm"}, {"eco": "rpm", "pins": []}, "BAD_PART"),
            ([1], {"eco": "rpm", "pins": []}, "BAD_PART"),
        ]
        for p, pins, code in cases:
            rc, out, _ = self.run_write(p, pins)
            self.assertEqual(rc, 1, (pins, out))
            self.assertTrue(out.startswith("ERROR " + code), out)

    def test_write_feed_drop(self):
        feed = {"id": "clamav-db", "file": "main.cvd", "sha256": SHA}
        rc, out, seen = self.run_write({"drop": "drop-20261124-5-feed", "eco": "feed", "files": []},
                                       {"eco": "feed", "pins": [], "feeds": [feed]})
        self.assertEqual(rc, 0, out)
        self.assertEqual(seen["rec"]["feeds"], [feed])


class SentAndPinsOut(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, "f.json")

    def put(self, text):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(text)

    def test_load_sent_good(self):
        self.put(json.dumps({"sent": {"raw:u:" + SHA: "drop-20261124-5-raw"}}))
        self.assertEqual(lg.load_sent(self.path), {"raw:u:" + SHA: "drop-20261124-5-raw"})
        self.put(json.dumps({"sent": {}}))
        self.assertEqual(lg.load_sent(self.path), {})

    def assertBad(self):
        with self.assertRaises(lg.LedgerError) as cm:
            lg.load_sent(self.path)
        self.assertEqual(cm.exception.code, "BAD_SENT")

    def test_load_sent_missing_file(self):
        self.assertBad()

    def test_load_sent_bad_json(self):
        self.put("{not json")
        self.assertBad()

    def test_load_sent_wrong_shape(self):
        for text in ('[]', '{}', '{"sent": []}', '{"sent": {"k": 5}}', '{"sent": {"k": null}}', '"x"'):
            self.put(text)
            self.assertBad()

    def test_write_pins_out_round_trips_through_make_record(self):
        feed = {"id": "f", "file": "main.cvd", "sha256": SHA}
        lg.write_pins_out(self.path, "feed", [], [feed])
        with open(self.path, encoding="utf-8", newline="") as f:
            text = f.read()
        self.assertTrue(text.endswith("}\n") and "\r" not in text)
        doc = json.loads(text)
        self.assertEqual(list(doc), ["eco", "feeds", "pins"], "sorted keys")
        lg.make_record("drop-20261124-5-feed", doc["eco"], 5, COMMIT, "2026-11-24T02:00:00Z", False, doc["pins"], doc["feeds"])

    def test_write_pins_out_repo_pin_round_trips(self):
        pin = {"id": "snap", "key": lg.repo_pin_key("snap", "1:bind-9.18-1.el10.x86_64"), "sha256": SHA}
        lg.write_pins_out(self.path, "rpm", [pin], [])
        with open(self.path, encoding="utf-8") as f:
            doc = json.load(f)
        self.assertEqual(doc["pins"], [pin])
        rec = lg.make_record("drop-20261124-5-rpm", doc["eco"], 5, COMMIT, "2026-11-24T02:00:00Z", False,
                             doc["pins"], doc["feeds"])
        self.assertEqual(rec["pins"], [pin])

    def test_write_pins_out_rpm_pin(self):
        pin = {"id": "p", "key": "rpm:https://r/:a-1-1.x86_64", "sha256": SHA}
        lg.write_pins_out(self.path, "rpm", [pin], [])
        with open(self.path, encoding="utf-8") as f:
            doc = json.load(f)
        lg.make_record("drop-20261124-5-rpm", doc["eco"], 5, COMMIT, "2026-11-24T02:00:00Z", False, doc["pins"], doc["feeds"])


if __name__ == "__main__":
    unittest.main()
