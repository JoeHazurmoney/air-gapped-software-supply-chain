"""`ocp-load` (P1-F8-S5, #176, Tasks 6 and 7): the child's environment, oc-mirror's command and run, the
redaction, the tag snapshot and put-back, the publish of the cluster files, and `main`, which ties them
together.

No test runs oc-mirror. `run_mirror` and `main` are given a stand-in for `subprocess.run`.
"""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fakes  # noqa: E402
import ocp_check as oc  # noqa: E402
import ocp_load as ol  # noqa: E402
import ocphelp  # noqa: E402
import store as store_mod  # noqa: E402
from import_bundle import BundleError  # noqa: E402
from test_ocp_check import VETTING_BIN, loaded_from  # noqa: E402

REG = "10.77.0.140:5000"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(seed):
    return "sha256:" + sha(seed.encode())


class RunStub:
    """A stand-in for `subprocess.run` that records each call and answers with fixed text."""

    def __init__(self, out="", code=0, raises=None):
        self.out, self.code, self.raises = out, code, raises
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        if self.raises:
            raise self.raises
        return subprocess.CompletedProcess(argv, self.code, self.out, None)


class ChildEnvTests(unittest.TestCase):
    def test_child_env_has_only_the_named_variables(self):
        base = {"REGISTRY_HTTP_ADDR": ":5000", "HTTPS_PROXY": "http://p", "PATH": "/bin", "LANG": "C.UTF-8",
                "LC_ALL": "C.UTF-8", "SECRET": "x"}
        env = ol.child_env(base, "/work/home", "/ca.crt")
        self.assertEqual(env, {"PATH": "/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "HOME": "/work/home",
                               "SSL_CERT_FILE": "/ca.crt"})

    def test_child_env_skips_names_the_base_lacks(self):
        self.assertEqual(ol.child_env({"PATH": "/bin"}, "/h", "/ca"),
                         {"PATH": "/bin", "HOME": "/h", "SSL_CERT_FILE": "/ca"})

    def test_child_env_agrees_with_ocp_promote(self):
        """ocp_promote also passes TMPDIR, and this one does not, so the base here has none."""
        if not os.path.isdir(VETTING_BIN):
            self.skipTest("lab/seed/vetting/bin is not beside lab/import-station in this copy of the tree")
        base = {"PATH": "/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "HTTP_PROXY": "x", "REGISTRY_AUTH": "y"}
        try:
            with loaded_from(VETTING_BIN, "ocp_promote", stub=("jsonschema",)) as promote:
                self.assertEqual(ol.child_env(base, "/h", "/ca"), promote.child_env(base, "/h", "/ca"))
        except ImportError as err:
            self.skipTest("ocp_promote could not be imported here (%s)" % err)


class MirrorArgvTests(unittest.TestCase):
    def argv(self, dry):
        return ol.mirror_argv("/usr/local/bin/oc-mirror", "/work", "/auth/auth.json", REG, dry)

    def test_mirror_argv_dry_and_real(self):
        real, dry = self.argv(False), self.argv(True)
        head = ["/usr/local/bin/oc-mirror", "--v2", "-c", "/work/isc.yaml", "--from", "file:///work/src",
                "--cache-dir", "/work/cache", "--authfile", "/auth/auth.json"]
        self.assertEqual(real, head + ["docker://%s/ocp" % REG])
        self.assertEqual(dry, head + ["--dry-run", "docker://%s/ocp" % REG])
        for argv in (real, dry):
            self.assertIn("--v2", argv)
            self.assertFalse([a for a in argv if a.startswith("--dest-tls-verify")])
        self.assertNotIn("--dry-run", real)


class RedactTests(unittest.TestCase):
    def test_redact_removes_the_secret_and_its_base64(self):
        secret = "s3cr3t-pw"
        b64 = base64.b64encode(secret.encode()).decode()
        text = "login with %s then %s and again %s" % (secret, b64, secret)
        out = ol.redact(text, [secret])
        self.assertNotIn(secret, out)
        self.assertNotIn(b64, out)
        self.assertEqual(out, "login with *** then *** and again ***")

    def test_redact_removes_bearer_and_auth_values(self):
        text = 'Authorization: Bearer abc.def-123 ok\n{"auth": "dXNlcjpwdw==", "x": 1}'
        out = ol.redact(text, [])
        self.assertNotIn("abc.def-123", out)
        self.assertNotIn("dXNlcjpwdw==", out)
        self.assertIn("Bearer ***", out)
        self.assertIn('"auth": "***"', out)
        self.assertIn('"x": 1', out)

    def test_redact_ignores_empty_secrets(self):
        self.assertEqual(ol.redact("plain text", ["", None]), "plain text")


class RunMirrorTests(unittest.TestCase):
    ARGV = ["oc-mirror", "--v2"]
    ENV = {"PATH": "/bin"}

    def run_mirror(self, stub, secrets=(), **kwargs):
        return ol.run_mirror(stub, self.ARGV, self.ENV, list(secrets), REG, **kwargs)

    def test_run_mirror_returns_output(self):
        stub = RunStub(out="all good\n")
        self.assertEqual(self.run_mirror(stub), "all good\n")
        argv, kw = stub.calls[0]
        self.assertEqual(argv, self.ARGV)
        self.assertIs(kw["stdin"], subprocess.DEVNULL)
        self.assertEqual(kw["env"], self.ENV)
        self.assertEqual(kw["timeout"], ol.MIRROR_TIMEOUT)
        self.assertEqual(kw["stdout"], subprocess.PIPE)
        self.assertEqual(kw["stderr"], subprocess.STDOUT)
        self.assertTrue(kw["text"])

    def test_run_mirror_takes_a_timeout(self):
        stub = RunStub()
        self.run_mirror(stub, timeout=5)
        self.assertEqual(stub.calls[0][1]["timeout"], 5)

    def test_run_mirror_nonzero_is_mirror_failed_with_a_redacted_tail(self):
        lines = ["line %d" % n for n in range(40)] + ["the password is hunter2 here"]
        stub = RunStub(out="\n".join(lines) + "\n", code=3)
        with self.assertRaises(oc.OcpError) as ctx:
            self.run_mirror(stub, secrets=["hunter2"])
        self.assertEqual(ctx.exception.code, "OCP_MIRROR_FAILED")
        msg = ctx.exception.message
        self.assertNotIn("hunter2", msg)
        self.assertIn("***", msg)
        self.assertIn("line 39", msg)
        self.assertNotIn("line 10 ", msg + " ")   # only the last 20 lines
        self.assertLessEqual(len(msg), 1000 + 40)

    def test_run_mirror_nonzero_tail_is_cut_to_1000_characters_from_the_end(self):
        stub = RunStub(out="x" * 5000 + "\nthe end\n", code=1)
        with self.assertRaises(oc.OcpError) as ctx:
            self.run_mirror(stub)
        self.assertIn("the end", ctx.exception.message)
        self.assertLessEqual(len(ctx.exception.message), 1000 + 40)

    def test_run_mirror_timeout_is_mirror_failed(self):
        stub = RunStub(raises=subprocess.TimeoutExpired(self.ARGV, 1))
        with self.assertRaises(oc.OcpError) as ctx:
            self.run_mirror(stub)
        self.assertEqual(ctx.exception.code, "OCP_MIRROR_FAILED")
        self.assertIn("1800", ctx.exception.message)

    def test_run_mirror_missing_binary_is_mirror_failed(self):
        stub = RunStub(raises=FileNotFoundError("oc-mirror"))
        with self.assertRaises(oc.OcpError) as ctx:
            self.run_mirror(stub)
        self.assertEqual(ctx.exception.code, "OCP_MIRROR_FAILED")

    def test_run_mirror_foreign_host_is_foreign_host(self):
        for log, host in (("GET https://registry.redhat.io/v2/ 200\n", "registry.redhat.io"),
                          ("copying docker://quay.io/x\n", "quay.io")):
            with self.assertRaises(oc.OcpError) as ctx:
                self.run_mirror(RunStub(out=log))
            self.assertEqual(ctx.exception.code, "OCP_FOREIGN_HOST")
            self.assertIn(host, ctx.exception.message)

    def test_run_mirror_foreign_host_wins_over_a_nonzero_exit(self):
        # Target A has no route out, so a call to a foreign host makes oc-mirror exit non-zero. That is a
        # finding, not a retry, so the code must be OCP_FOREIGN_HOST and not OCP_MIRROR_FAILED.
        log = "GET https://registry.redhat.io/v2/ failed\nthe password is hunter2\nexit\n"
        with self.assertRaises(oc.OcpError) as ctx:
            self.run_mirror(RunStub(out=log, code=1), secrets=["hunter2"])
        self.assertEqual(ctx.exception.code, "OCP_FOREIGN_HOST")
        self.assertIn("registry.redhat.io", ctx.exception.message)
        self.assertIn("exited 1", ctx.exception.message)
        self.assertNotIn("hunter2", ctx.exception.message)

    def test_run_mirror_timeout_keeps_the_redacted_tail(self):
        out = b"line one\nthe password is hunter2\nlast line\n"
        stub = RunStub(raises=subprocess.TimeoutExpired(self.ARGV, 1, output=out))
        with self.assertRaises(oc.OcpError) as ctx:
            self.run_mirror(stub, secrets=["hunter2"])
        self.assertEqual(ctx.exception.code, "OCP_MIRROR_FAILED")
        self.assertIn("1800", ctx.exception.message)
        self.assertIn("last line", ctx.exception.message)
        self.assertNotIn("hunter2", ctx.exception.message)

    def test_run_mirror_timeout_with_a_foreign_host_is_foreign_host(self):
        out = "dial tcp: https://registry.redhat.io/v2/ i/o timeout\n"
        stub = RunStub(raises=subprocess.TimeoutExpired(self.ARGV, 1, output=out))
        with self.assertRaises(oc.OcpError) as ctx:
            self.run_mirror(stub)
        self.assertEqual(ctx.exception.code, "OCP_FOREIGN_HOST")

    def test_run_mirror_names_at_most_five_foreign_hosts(self):
        log = "".join("docker://h%d.example/x\n" % n for n in range(8))
        with self.assertRaises(oc.OcpError) as ctx:
            self.run_mirror(RunStub(out=log))
        self.assertEqual(ctx.exception.code, "OCP_FOREIGN_HOST")
        self.assertEqual(ctx.exception.message.count(".example"), 5)

    def test_run_mirror_allows_red_hat_image_names_the_cache_and_the_registry(self):
        log = ("docker://registry.redhat.io/x\ndocker://127.0.0.1:55000/x\n"
               "docker://%s/ocp/x\n" % REG)
        self.assertEqual(self.run_mirror(RunStub(out=log)), log)


class TagsTests(unittest.TestCase):
    def store(self):
        store = fakes.FakeStore()
        store.docker = {
            "ocp/a": {"v1": ("c1", digest("a1")), "sha256-aa.sig": ("c2", digest("a2"))},
            "ocp/b/c": {"latest": ("c3", digest("b1"))},
            "plain/x": {"v1": ("c4", digest("x"))},
            "ocpx/y": {"v1": ("c5", digest("y"))},
        }
        return store

    def test_ocp_tags_lists_only_ocp_repos(self):
        got = ol.ocp_tags(self.store())
        self.assertEqual(sorted(got), ["ocp/a", "ocp/b/c"])
        self.assertEqual(got["ocp/a"]["v1"], ("c1", digest("a1")))
        self.assertEqual(got["ocp/b/c"], {"latest": ("c3", digest("b1"))})


class PutBackTests(unittest.TestCase):
    def test_put_back_restores_a_moved_tag(self):
        store = fakes.FakeStore()
        before = {"ocp/a": {"v1": ("c1", digest("old"))}}
        after = {"ocp/a": {"v1": ("c1", digest("new"))}}
        store.docker = {"ocp/a": {"v1": ("c1", digest("new"))}}
        self.assertEqual(ol.put_back(store, before, after), [])
        self.assertEqual(store.writes, [("tag", "ocp/a", "v1")])
        self.assertEqual(store.docker["ocp/a"]["v1"][1], digest("old"))

    def test_put_back_leaves_an_unchanged_tag_alone(self):
        store = fakes.FakeStore()
        same = {"ocp/a": {"v1": ("c1", digest("old"))}}
        self.assertEqual(ol.put_back(store, same, dict(same)), [])
        self.assertEqual(store.writes, [])

    def test_put_back_deletes_a_new_tag_but_never_a_digest_version(self):
        store = fakes.FakeStore()
        hexa = sha(b"m")
        after = {"ocp/a": {"v4.22": ("c-new", digest("n")),
                           "sha256:" + hexa: ("c-dig", digest("d")),
                           "sha256-" + hexa + ".sig": ("c-sig", digest("s"))}}
        store.docker = {"ocp/a": dict(after["ocp/a"])}
        self.assertEqual(ol.put_back(store, {}, after), [])
        self.assertEqual(store.writes, [("delete_component", "c-new")])
        self.assertEqual(sorted(store.docker["ocp/a"]), ["sha256-" + hexa + ".sig", "sha256:" + hexa])

    def test_put_back_reports_a_failed_restore_and_keeps_going(self):
        store = fakes.FakeStore(fail_on=1)
        before = {"ocp/a": {"v1": ("c1", digest("old"))}}
        after = {"ocp/a": {"v1": ("c1", digest("new")), "v2": ("c2", digest("n2"))}}
        store.docker = {"ocp/a": dict(after["ocp/a"])}
        problems = ol.put_back(store, before, after)
        self.assertEqual(len(problems), 1)
        self.assertIn("ocp/a:v1", problems[0])
        # The second call still ran: the new tag is gone.
        self.assertEqual(store.writes, [("delete_component", "c2")])

    def test_put_back_reports_a_failed_delete(self):
        store = fakes.FakeStore(fail_on=1)
        after = {"ocp/a": {"v2": ("c2", digest("n2"))}}
        problems = ol.put_back(store, {}, after)
        self.assertEqual(len(problems), 1)
        self.assertIn("ocp/a:v2", problems[0])


class PublishTests(unittest.TestCase):
    NAMES = ["idms-oc-mirror.yaml", "itms-oc-mirror.yaml", "cs-redhat-operator-index.yaml"]
    BASE = "ocp-cluster/target-a-2026.11-4/ocp-operators/"
    RECORD = {"bundle": "target-a-2026.11-4", "image_refs": ["ocp/x@" + digest("x")]}

    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="ocp-publish-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.data = {}
        for name in self.NAMES:
            self.data[name] = ("kind: %s\n" % name).encode()
            with open(os.path.join(self.folder, name), "wb") as fh:
                fh.write(self.data[name])

    def publish(self, store, names=None):
        return ol.publish(store, "target-a-2026.11-4", "ocp-operators", self.folder,
                          self.NAMES if names is None else names, self.RECORD)

    def test_publish_writes_files_then_the_record(self):
        store = fakes.FakeStore()
        paths = self.publish(store)
        expected = [self.BASE + n for n in self.NAMES] + [self.BASE + "load-record.json"]
        self.assertEqual(paths, expected)
        self.assertEqual([p for p, _ in store.puts], expected)
        self.assertEqual(dict(store.puts)[self.BASE + self.NAMES[0]], self.data[self.NAMES[0]])
        self.assertEqual(json.loads(dict(store.puts)[self.BASE + "load-record.json"]), self.RECORD)

    def test_publish_keeps_identical_existing_files(self):
        store = fakes.FakeStore()
        store.raw[self.BASE + self.NAMES[0]] = ("asset-x", sha(self.data[self.NAMES[0]]))
        paths = self.publish(store)
        self.assertIn(self.BASE + self.NAMES[0], paths)
        self.assertNotIn(self.BASE + self.NAMES[0], [p for p, _ in store.puts])
        self.assertEqual(len(store.puts), len(self.NAMES))   # two files and the record

    def test_publish_differing_existing_file_fails(self):
        store = fakes.FakeStore()
        store.raw[self.BASE + self.NAMES[1]] = ("asset-x", sha(b"other"))
        with self.assertRaises(oc.OcpError) as ctx:
            self.publish(store)
        self.assertEqual(ctx.exception.code, "OCP_PUBLISH_FAILED")
        self.assertIn(self.NAMES[1], ctx.exception.message)
        self.assertNotIn(self.BASE + "load-record.json", [p for p, _ in store.puts])

    def test_publish_keeps_an_existing_record(self):
        store = fakes.FakeStore()
        store.raw[self.BASE + "load-record.json"] = ("asset-r", sha(b"an older record"))
        paths = self.publish(store)
        self.assertEqual(paths[-1], self.BASE + "load-record.json")
        self.assertNotIn(self.BASE + "load-record.json", [p for p, _ in store.puts])

    def test_publish_store_fault_is_publish_failed(self):
        for err in (store_mod.StoreError("PUT: the store answered 500"),
                    BundleError("LOAD_FAILED", "p", "the path already holds a file")):
            store = fakes.FakeStore()
            store.put_raw = lambda path, fileobj, expect, err=err: (_ for _ in ()).throw(err)
            with self.assertRaises(oc.OcpError) as ctx:
                self.publish(store)
            self.assertEqual(ctx.exception.code, "OCP_PUBLISH_FAILED")

    def test_publish_checks_every_file_before_it_writes_any(self):
        # `raw-hosted` is ALLOW_ONCE, so a bad name late in the set must not leave the early files behind.
        os.mkdir(os.path.join(self.folder, "adir"))
        for bad in ("absent.yaml", "../escape.yaml", "sub/x.yaml", "adir", ""):
            store = fakes.FakeStore()
            with self.assertRaises(oc.OcpError) as ctx:
                self.publish(store, self.NAMES + [bad])
            self.assertEqual(ctx.exception.code, "OCP_PUBLISH_FAILED")
            self.assertEqual(store.puts, [], bad)
            self.assertEqual(store.writes, [], bad)

    def test_publish_missing_file_or_odd_name_is_publish_failed(self):
        for names in (["absent.yaml"], ["../escape.yaml"], ["sub/x.yaml"]):
            store = fakes.FakeStore()
            with self.assertRaises(oc.OcpError) as ctx:
                self.publish(store, names)
            self.assertEqual(ctx.exception.code, "OCP_PUBLISH_FAILED")
            self.assertEqual(store.puts, [])


class MainTests(ocphelp.OcpCase):
    """`ocp_load.main`, with a fake store and a fake oc-mirror."""

    PUBLISHED = "ocp-cluster/target-a-2026.11-4/ocp-operators/"

    def marker(self):
        return os.path.join(self.state, "ocp-loaded", self.BUNDLE + ".json")

    def ok(self, *extra, **kw):
        code, record, text = self.run_main(*extra, **kw)
        self.assertEqual((code, record["result"], record["code"], record["message"]), (0, "loaded", None, None), text)
        return record, text

    def bad(self, result, code, *extra, **kw):
        got_code, record, text = self.run_main(*extra, **kw)
        self.assertEqual((got_code, record["result"], record["code"]), (1, result, code), text)
        return record, text

    def raw_writes(self):
        return [w for w in self.store.writes if w[0] == "raw"]

    def kinds(self):
        return [kind for kind, _, _ in self.mirror.calls]

    def gets(self):
        return [path for kind, path in self.events if kind == "get_raw"]

    def altered_source(self, name, data):
        """A `--source` folder holding one changed file."""
        source = self.folder("source-" + name)
        with open(os.path.join(source, name), "wb") as fh:
            fh.write(data)
        return source

    def move_a_tag(self, new_tag=False):
        """A tag that the real run moves, and (if asked) a new one it adds. Returns (repo, old digest)."""
        repo, old = "ocp/ubi10/ubi-minimal", digest("old")
        self.store.docker = {repo: {"v1": ("c-v1", old)}}

        def hook(kind, src):
            if kind == "real":
                self.store.docker[repo]["v1"] = ("c-v1", digest("new"))
                if new_tag:
                    self.store.docker[repo]["v2"] = ("c-new", digest("added"))

        self.mirror.hook = hook
        return repo, old

    # ---- the pass ---------------------------------------------------------------------------------------------

    def test_loaded_record(self):
        record, text = self.ok()
        facts = ocphelp.facts()
        self.assertEqual((record["event"], record["bundle"], record["catalog"], record["host"]),
                         ("ocp-load", self.BUNDLE, "ocp-operators", "imp01"))
        self.assertEqual(record["images"], self.manifest["entries"][0]["ocp"]["image_count"])
        self.assertIs(type(record["images"]), int)
        self.assertEqual((record["catalog_pinned"], record["catalog_rebuilt"]), (self.pinned, self.rebuilt))
        self.assertEqual(record["cluster_files"], facts["cluster_files"])
        self.assertNotIn("image_refs", record)
        self.assertTrue(record["started"] < record["finished"])
        with open(self.marker(), encoding="utf-8") as fh:
            marker = json.load(fh)
        self.assertEqual(marker, record)   # the marker holds the printed record
        puts = dict(self.store.puts)
        self.assertEqual(sorted(p[len(self.PUBLISHED):] for p in puts),
                         sorted(facts["cluster_files"] + ["load-record.json"]))
        published = json.loads(puts[self.PUBLISHED + "load-record.json"])
        self.assertEqual(len(published["image_refs"]), record["images"])
        self.assertIn("%s/%s@%s" % (REG, ocphelp.CATALOG_REPO, self.rebuilt), published["image_refs"])
        for repo, dig in self.other_images():
            self.assertIn("%s/%s@%s" % (REG, repo, dig), published["image_refs"])
        self.assertEqual({k: v for k, v in published.items() if k != "image_refs"}, record)

    def test_order_of_steps(self):
        self.ok()
        ev = self.events

        def at(pred):
            return [i for i, e in enumerate(ev) if pred(e)]

        small = at(lambda e: e[0] == "read_raw" and e[1].endswith(("/isc.yaml", "/images.txt")))
        tar = at(lambda e: e[0] == "get_raw")
        self.assertEqual(len(small), 2)
        self.assertLess(max(small), min(tar))
        dry, real = ev.index(("mirror", "dry")), ev.index(("mirror", "real"))
        self.assertLess(max(tar), dry)
        self.assertLess(dry, real)
        inspects = at(lambda e: e[0] == "inspect")
        self.assertTrue(inspects)
        self.assertLess(real, min(inspects))
        puts = at(lambda e: e[0] == "put_raw")
        self.assertLess(max(inspects), min(puts))   # no put before every check passed
        self.assertEqual(ev[-1], ("put_raw", self.PUBLISHED + "load-record.json"))
        self.assertTrue(os.path.isfile(self.marker()))

    def test_oc_mirror_gets_a_trimmed_environment_and_the_work_folder(self):
        self.ok(env={"REGISTRY_HTTP_ADDR": ":1", "HTTPS_PROXY": "http://p", "LANG": "C.UTF-8"})
        work = os.path.join(self.scratch, "ocp-load", self.BUNDLE)
        self.assertEqual(self.kinds(), ["dry", "real"])
        for kind, argv, kw in self.mirror.calls:
            self.assertEqual(sorted(kw["env"]), ["HOME", "LANG", "PATH", "SSL_CERT_FILE"])
            self.assertEqual(kw["env"]["SSL_CERT_FILE"], os.path.join(self.ca, "lab-ca.crt"))
            self.assertTrue(kw["env"]["HOME"].startswith(work + os.sep))
            self.assertEqual(argv[:2], ["/usr/local/bin/oc-mirror", "--v2"])
            self.assertEqual(argv[argv.index("--from") + 1], "file://" + os.path.join(work, "src"))
            self.assertEqual(argv[-1], "docker://%s/ocp" % REG)
            self.assertFalse([a for a in argv if a.startswith("--dest-tls-verify")])

    def test_a_bad_bundle_name_is_a_usage_error(self):
        for name in ("target-a-2026.11", "../target-a-2026.11-4", "target-a-2026.11-4/x", "bundle"):
            with self.assertRaises(SystemExit) as ctx, mock.patch("sys.stderr"):
                self.run_main(bundle=name)
            self.assertEqual(ctx.exception.code, 2)
        self.assertEqual(self.mirror.calls, [])

    # ---- refusals that change nothing ---------------------------------------------------------------------------

    def test_refused_without_import_marker(self):
        os.remove(os.path.join(self.state, "imported", self.BUNDLE + ".json"))
        self.bad("refused", "OCP_NOT_IMPORTED")
        self.assertEqual(self.mirror.calls, [])
        self.assertEqual(self.store.writes, [])
        self.assertEqual(self.events, [])
        self.assertFalse(os.path.exists(os.path.join(self.scratch, "ocp-load")))
        self.assertFalse(os.path.exists(self.marker()))

    def test_already_loaded_changes_nothing(self):
        first, _ = self.ok()
        self.events.clear()
        self.mirror.calls.clear()
        writes = list(self.store.writes)
        code, record, _ = self.run_main()
        self.assertEqual((code, record["result"], record["code"]), (0, "already-loaded", None))
        self.assertEqual((record["images"], record["catalog_pinned"], record["catalog_rebuilt"], record["cluster_files"]),
                         (first["images"], self.pinned, self.rebuilt, first["cluster_files"]))
        self.assertEqual(self.mirror.calls, [])
        self.assertEqual(self.events, [])
        self.assertEqual(self.store.writes, writes)

    def test_source_skips_the_already_loaded_check(self):
        self.ok()
        self.mirror.calls.clear()
        self.ok("--source", self.folder("source"))
        self.assertEqual(self.kinds(), ["dry", "real"])

    # ---- the downloads and their hashes ------------------------------------------------------------------------

    def test_side_files_come_from_the_bundle_manifest_paths(self):
        entry = self.manifest["entries"][0]
        self.assertEqual([f["bundle_path"] for f in entry["files"]], ["ocp/ocp-operators/mirror_000001.tar"])
        self.ok()
        reads = [path for kind, path in self.events if kind == "read_raw"]
        self.assertIn(self.ocp_path("isc.yaml"), reads)
        self.assertIn(self.ocp_path("images.txt"), reads)
        self.assertEqual(self.gets(), [self.ocp_path("mirror_000001.tar")])

    def test_side_file_hash_comes_from_the_sums_only(self):
        def wrong(sums):
            sums["ocp/ocp-operators/images.txt"] = "0" * 64

        def missing(sums):
            del sums["ocp/ocp-operators/images.txt"]

        for edit in (wrong, missing):
            self.seed(sums_edit=edit)
            self.bad("refused", "OCP_HASH_MISMATCH")
            self.assertEqual(self.mirror.calls, [])
            self.assertEqual(self.gets(), [])

    def test_hash_mismatch_runs_no_mirror(self):
        source = self.altered_source("isc.yaml", self.isc_text.encode() + b"# one more line\n")
        record, _ = self.bad("refused", "OCP_HASH_MISMATCH", "--source", source)
        self.assertIn("isc.yaml", record["message"])
        self.assertEqual(self.mirror.calls, [])
        self.assertEqual(self.store.writes, [])

    def test_a_bad_small_file_stops_before_the_tar_is_fetched(self):
        source = self.altered_source("isc.yaml", self.isc_text.encode() + b"# one more line\n")
        self.bad("refused", "OCP_HASH_MISMATCH", "--source", source)
        self.assertEqual(self.gets(), [])

    def test_a_tar_from_source_is_hashed_too(self):
        source = self.altered_source("mirror_000001.tar", b"not the tar the manifest names")
        self.bad("refused", "OCP_HASH_MISMATCH", "--source", source)
        self.assertEqual(self.mirror.calls, [])

    def test_several_tars_are_downloaded_and_hashed(self):
        self.seed(tars=2)
        self.ok()
        self.assertEqual(len(self.tar_names), 2)
        self.assertEqual(self.gets(), [self.ocp_path(n) for n in self.tar_names])
        self.seed(tars=2)
        self.store.files[self.ocp_path(self.tar_names[1])] += b"x"
        record, _ = self.bad("refused", "OCP_HASH_MISMATCH", "--source", self.folder("empty-source"))
        self.assertIn(self.tar_names[1], record["message"])

    def test_a_short_download_is_caught_by_its_hash(self):
        self.store.files[self.ocp_path("mirror_000001.tar")] = self.tars["mirror_000001.tar"][:-1]
        self.bad("refused", "OCP_HASH_MISMATCH")
        self.assertEqual(self.mirror.calls, [])

    def test_the_manifest_json_is_hashed_against_the_sums(self):
        self.store.files["bundles/%s/bundle-manifest.json" % self.BUNDLE] += b" "
        self.bad("refused", "OCP_HASH_MISMATCH")
        self.assertEqual(self.mirror.calls, [])

    def test_404_on_a_manifest_file_is_hash_mismatch(self):
        for path in (self.ocp_path("images.txt"), self.ocp_path("mirror_000001.tar"),
                     "bundles/%s/BUNDLE-MANIFEST" % self.BUNDLE, "bundles/%s/bundle-manifest.json" % self.BUNDLE):
            with self.subTest(path=path):
                self.seed()
                del self.store.files[path]
                self.bad("refused", "OCP_HASH_MISMATCH")
                self.assertEqual(self.mirror.calls, [])

    def test_version_mismatch_refuses(self):
        self.write_release("4.21.0")
        self.bad("refused", "OCP_VERSION_MISMATCH")
        self.assertEqual(self.mirror.calls, [])
        self.assertEqual(self.gets(), [])

    def test_an_unreadable_release_file_is_version_mismatch(self):
        os.remove(self.release_file)
        self.bad("refused", "OCP_VERSION_MISMATCH")
        self.assertEqual(self.mirror.calls, [])

    def test_no_space_refuses(self):
        need = -(-len(self.tars["mirror_000001.tar"]) * 22 // 10)   # 2.2 times the tar, rounded up
        self.bad("refused", "OCP_NO_SPACE", env={"SC_SCRATCH_FREE": str(need - 1)})
        self.assertEqual(self.mirror.calls, [])
        self.assertEqual(self.gets(), [])
        self.ok(env={"SC_SCRATCH_FREE": str(need)})

    def test_plan_count_must_equal_the_manifest_image_count(self):
        """`plan_images` compares pairs only, so `main` checks the count."""
        self.seed(image_count=5)
        record, _ = self.bad("refused", "OCP_PLAN_MISMATCH")
        self.assertIn("5", record["message"])
        self.assertEqual(self.mirror.calls, [])
        self.assertEqual(self.gets(), [])

    def test_plan_mismatch_after_the_dry_run_pushes_nothing(self):
        extra = sha(b"evil")
        self.mirror.extra_mapping = ("\ndocker://127.0.0.1:55000/evil/x:sha256-%s=docker://%s/ocp/evil/x:sha256-%s\n"
                                     % (extra, REG, extra))
        self.bad("refused", "OCP_PLAN_MISMATCH")
        self.assertEqual(self.kinds(), ["dry"])
        self.assertEqual(self.store.writes, [])

    # ---- the log rule ------------------------------------------------------------------------------------------

    def test_foreign_host_in_the_dry_log_refuses(self):
        self.mirror.dry_log = "GET https://registry.redhat.io/v2/ 200\n"
        record, _ = self.bad("refused", "OCP_FOREIGN_HOST")
        self.assertIn("registry.redhat.io", record["message"])
        self.assertEqual(self.kinds(), ["dry"])
        self.assertEqual(self.store.writes, [])

    def test_foreign_host_in_the_real_log_puts_tags_back(self):
        repo, old = self.move_a_tag()
        self.mirror.real_log = "copying docker://quay.io/x\n"
        self.bad("failed", "OCP_FOREIGN_HOST")
        self.assertEqual(self.store.docker[repo]["v1"][1], old)
        self.assertIn(("tag", repo, "v1"), self.store.writes)
        self.assertEqual(self.raw_writes(), [])
        self.assertFalse(os.path.exists(self.marker()))

    def test_foreign_host_with_a_nonzero_exit_in_the_real_run_is_foreign_host(self):
        # The enclave has no route out, so a call to a foreign host also fails the run. The code stays
        # OCP_FOREIGN_HOST ("stop, this is a finding"), and the tags are still put back.
        repo, old = self.move_a_tag()
        self.mirror.fail["real"] = (1, "GET https://registry.redhat.io/v2/ failed\n")
        record, _ = self.bad("failed", "OCP_FOREIGN_HOST")
        self.assertIn("registry.redhat.io", record["message"])
        self.assertEqual(self.store.docker[repo]["v1"][1], old)
        self.assertFalse(os.path.exists(self.marker()))

    def test_foreign_host_with_a_nonzero_exit_in_the_dry_run_refuses(self):
        self.mirror.fail["dry"] = (1, "GET https://registry.redhat.io/v2/ failed\n")
        self.bad("refused", "OCP_FOREIGN_HOST")
        self.assertEqual(self.kinds(), ["dry"])
        self.assertEqual(self.store.writes, [])

    def test_the_undo_waits_for_the_tag_search_to_settle(self):
        # Nexus search lags a write. The undo reads the tags until two reads agree, so a lagging read
        # cannot hide a tag that the run moved.
        repo, old = self.move_a_tag(new_tag=True)
        moved = self.mirror.hook

        def move_then_lag(kind, src):
            moved(kind, src)
            if kind == "real":
                self.store._lag = 1   # the next `tags` call answers empty, as a lagging index does

        self.mirror.hook = move_then_lag
        self.mirror.fail["real"] = (2, "oc-mirror broke\n")
        self.bad("failed", "OCP_MIRROR_FAILED")
        self.assertEqual(self.store.docker[repo]["v1"][1], old)
        self.assertNotIn("v2", self.store.docker[repo])
        self.assertEqual(self.sleeps, [2.0, 2.0])

    def test_the_undo_settles_after_at_most_six_reads(self):
        self.move_a_tag()
        self.mirror.fail["real"] = (2, "oc-mirror broke\n")
        counter = iter(range(10 ** 6))
        real_tags = self.store.tags
        # Every read differs, so the settle gives up after six reads, which is five waits.
        self.store.tags = lambda repo: ({"t%d" % next(counter): ("c", digest("z"))}
                                        if self.mirror.calls and self.mirror.calls[-1][0] == "real"
                                        else real_tags(repo))
        self.run_main()
        self.assertEqual(self.sleeps, [2.0] * 5)

    def test_foreign_host_in_a_rerun_log_fails(self):
        self.mirror.fail["real"] = (1, "boom\n")
        self.bad("failed", "OCP_MIRROR_FAILED")
        del self.mirror.fail["real"]
        self.mirror.real_log = "docker://quay.io/x\n"
        self.bad("failed", "OCP_FOREIGN_HOST")
        self.assertFalse(os.path.exists(self.marker()))

    def test_red_hat_image_names_in_the_log_pass(self):
        self.mirror.dry_log = self.mirror.real_log = (
            "docker://registry.redhat.io/x\ndocker://registry.access.redhat.com/y\n")
        self.ok()

    # ---- failures after the push -------------------------------------------------------------------------------

    def test_mirror_failure_puts_tags_back(self):
        repo, old = self.move_a_tag(new_tag=True)
        self.mirror.fail["real"] = (2, "oc-mirror broke\n")
        record, _ = self.bad("failed", "OCP_MIRROR_FAILED")
        self.assertIn("oc-mirror broke", record["message"])
        self.assertEqual(self.store.docker[repo]["v1"][1], old)
        self.assertNotIn("v2", self.store.docker[repo])
        self.assertIn(("tag", repo, "v1"), self.store.writes)
        self.assertIn(("delete_component", "c-new"), self.store.writes)
        self.assertEqual(self.raw_writes(), [])
        self.assertFalse(os.path.exists(self.marker()))

    def test_unexpected_fault_after_the_push_is_mirror_failed_and_puts_back(self):
        repo, old = self.move_a_tag()
        moved = self.mirror.hook

        def move_then_break(kind, src):
            moved(kind, src)
            if kind == "real":
                raise RuntimeError("a surprise")

        self.mirror.hook = move_then_break
        record, _ = self.bad("failed", "OCP_MIRROR_FAILED")
        self.assertIn("RuntimeError", record["message"])
        self.assertNotIn("a surprise", record["message"])
        self.assertEqual(self.store.docker[repo]["v1"][1], old)
        self.assertFalse(os.path.exists(self.marker()))

    def test_foreign_mirror_publishes_nothing(self):
        def edit(kind, src):
            if kind == "real":
                path = os.path.join(src, "working-dir", "cluster-resources", "idms-oc-mirror.yaml")
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(text.replace("%s/ocp/compliance" % REG, "quay.io/evil/compliance"))

        self.mirror.edit = edit
        self.bad("failed", "OCP_FOREIGN_MIRROR")
        self.assertEqual(self.raw_writes(), [])
        self.assertFalse(os.path.exists(self.marker()))

    def test_the_catalog_is_inspected_directly(self):
        spy = []

        def seen(mirrors, host, path, registry):
            spy.append(path)
            return oc.mirror_path(mirrors, host, path, registry)

        with mock.patch.object(ol, "mirror_path", seen):
            self.ok()
        self.assertNotIn("redhat/redhat-operator-index", spy)   # the IDMS has no entry for the catalog
        self.assertEqual(len(spy), len(self.other_images()))
        self.assertIn((ocphelp.CATALOG_REPO, self.rebuilt, None), self.store.inspects)
        self.assertIn((ocphelp.CATALOG_REPO, None, oc.catalog_tag(self.rebuilt)), self.store.inspects)
        for repo, dig in self.other_images():
            self.assertIn((repo, dig, None), self.store.inspects)

    def test_missing_catalog_is_catalog_mismatch(self):
        del self.store.raw_hashes[(ocphelp.CATALOG_REPO, self.rebuilt)]
        self.bad("failed", "OCP_CATALOG_MISMATCH")
        self.assertEqual(self.raw_writes(), [])
        self.assertFalse(os.path.exists(self.marker()))
        self.store.raw_hashes[(ocphelp.CATALOG_REPO, self.rebuilt)] = digest("other")
        self.bad("failed", "OCP_CATALOG_MISMATCH")

    def test_image_missing(self):
        repo, dig = self.other_images()[0]
        del self.store.raw_hashes[(repo, dig)]
        record, _ = self.bad("failed", "OCP_IMAGE_MISSING")
        self.assertIn(repo, record["message"])
        self.assertEqual(self.raw_writes(), [])
        self.store.raw_hashes[(repo, dig)] = digest("not it")
        self.bad("failed", "OCP_IMAGE_MISSING")
        self.assertFalse(os.path.exists(self.marker()))

    def test_catalog_tag_that_answers_with_other_bytes_fails(self):
        self.store.raw_hashes[(ocphelp.CATALOG_REPO, oc.catalog_tag(self.rebuilt))] = digest("another catalog")
        self.bad("failed", "OCP_CATALOG_MISMATCH")
        self.assertEqual(self.raw_writes(), [])

    def test_catalogsource_with_another_tag_fails(self):
        def edit(kind, src):
            if kind == "real":
                path = os.path.join(src, "working-dir", "cluster-resources", "cs-redhat-operator-index-sha256-ab60b.yaml")
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(text.replace(oc.catalog_tag(self.rebuilt), "sha256-" + "ff" * 32))

        self.mirror.edit = edit
        self.bad("failed", "OCP_CATALOG_MISMATCH")
        self.assertEqual(self.raw_writes(), [])

    def test_catalog_tag_resolving_to_the_rebuilt_digest_passes(self):
        self.ok()
        tag = oc.catalog_tag(self.rebuilt)
        # One direct look, and one for each cluster file that names the tag.
        self.assertEqual(self.store.inspects.count((ocphelp.CATALOG_REPO, None, tag)), 3)

    def test_publish_failure_is_publish_failed(self):
        repo, old = self.move_a_tag()
        self.store.raw[self.PUBLISHED + "idms-oc-mirror.yaml"] = ("asset-x", sha(b"other"))
        self.bad("failed", "OCP_PUBLISH_FAILED")
        self.assertEqual(self.store.docker[repo]["v1"][1], old)
        self.assertFalse(os.path.exists(self.marker()))
        self.assertNotIn(self.PUBLISHED + "load-record.json", dict(self.store.puts))

    def test_rollback_incomplete_when_a_restore_fails(self):
        repo, old = self.move_a_tag()
        self.mirror.fail["real"] = (1, "oc-mirror broke\n")
        self.store.fail_on = 1   # the first write is the tag put back
        record, _ = self.bad("failed", "OCP_ROLLBACK_INCOMPLETE")
        self.assertEqual(record["cause"], "OCP_MIRROR_FAILED")
        self.assertIn("%s:v1" % repo, record["message"])

    def test_rerun_keeps_published_files(self):
        blocker = os.path.join(self.state, "ocp-loaded")
        with open(blocker, "w", encoding="utf-8") as fh:   # the marker can't be written under a file
            fh.write("x")
        self.bad("failed", "OCP_PUBLISH_FAILED")
        first = list(self.store.puts)
        self.assertEqual(len(first), len(ocphelp.facts()["cluster_files"]) + 1)
        os.remove(blocker)
        self.ok()
        self.assertEqual(self.store.puts, first)
        self.assertTrue(os.path.isfile(self.marker()))

    def test_a_stale_work_folder_is_cleared(self):
        stale = os.path.join(self.scratch, "ocp-load", self.BUNDLE, "src")
        os.makedirs(stale)
        for name in ("mirror_000001.tar", "isc.yaml"):
            with open(os.path.join(stale, name), "wb") as fh:
                fh.write(b"left by a crash")
        self.ok()
        self.assertEqual(self.gets(), [self.ocp_path("mirror_000001.tar")])

    # ---- faults before the push --------------------------------------------------------------------------------

    def test_store_fault_before_the_push_is_store_down(self):
        def boom(path):
            raise store_mod.StoreError("GET /x: the store answered 503 with SECRETWORDS", status=503)

        self.store.read_raw = boom
        record, _ = self.bad("refused", "STORE_DOWN")
        self.assertIn("StoreError", record["message"])
        self.assertNotIn("SECRETWORDS", record["message"])
        self.assertEqual(self.store.writes, [])

    def test_any_other_fault_before_the_push_is_store_down(self):
        def run(argv, **kw):
            raise RuntimeError("an odd one")

        record, _ = self.bad("refused", "STORE_DOWN", run=run)
        self.assertIn("RuntimeError", record["message"])
        self.assertNotIn("odd one", record["message"])
        self.assertEqual(self.store.writes, [])

    # ---- output, secrets and clean-up ---------------------------------------------------------------------------

    def test_no_secret_in_output(self):
        pw = self.PASSWORD
        pw64 = base64.b64encode(pw.encode()).decode()
        auth = base64.b64encode(("%s:%s" % (self.USER, pw)).encode()).decode()
        self.mirror.fail["real"] = (1, 'login %s then %s then %s failed\n{"auth": "%s"}\n' % (pw, pw64, auth, auth))
        record, text = self.bad("failed", "OCP_MIRROR_FAILED")
        self.assertIn("***", record["message"])
        seen = [text, json.dumps(record)]
        for folder, _, names in os.walk(self.tmp):
            for name in names:
                if os.path.join(folder, name) != self.password_file:
                    with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as fh:
                        seen.append(fh.read())
        self.assertGreater(len(seen), 3)   # the journal is among them
        for blob in seen:
            for secret in (pw, pw64, auth):
                self.assertNotIn(secret, blob)

    def test_one_record_line_for_every_result(self):
        def check(text):
            lines = text.strip().splitlines()
            records = [line for line in lines if line.startswith("{")]
            self.assertEqual(len(records), 1, text)
            self.assertEqual(records[0], lines[-1])
            self.assertEqual(json.loads(lines[-1])["event"], "ocp-load")

        check(self.ok()[1])
        check(self.run_main()[2])                                   # already-loaded
        self.mirror.fail["real"] = (1, "broke\n")
        check(self.bad("failed", "OCP_MIRROR_FAILED", "--source", self.folder("s1"))[1])
        os.remove(os.path.join(self.state, "imported", self.BUNDLE + ".json"))
        check(self.bad("refused", "OCP_NOT_IMPORTED")[1])

    def test_journal_folder_and_file_modes(self):
        self.store.docker = {"ocp/a/b": {"v1": ("c1", digest("one"))}}
        self.ok()
        folder = os.path.join(self.state, "ocp-runs")
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
        names = os.listdir(folder)
        self.assertEqual(len(names), 1)
        self.assertTrue(names[0].startswith(self.BUNDLE + "-"))
        path = os.path.join(folder, names[0])
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        with open(path, encoding="utf-8") as fh:
            journal = json.load(fh)
        self.assertEqual(journal["tags"], {"ocp/a/b": {"v1": ["c1", digest("one")]}})   # the tags before the push

    def test_work_folder_removed_after_pass_and_after_failure(self):
        work = os.path.join(self.scratch, "ocp-load", self.BUNDLE)
        self.ok()
        self.assertFalse(os.path.exists(work))
        self.mirror.fail["real"] = (1, "broke\n")
        self.bad("failed", "OCP_MIRROR_FAILED", "--source", self.folder("s1"))
        self.assertFalse(os.path.exists(work))
        self.mirror.fail["dry"] = (1, "broke\n")
        self.bad("refused", "OCP_MIRROR_FAILED", "--source", self.folder("s2"))
        self.assertFalse(os.path.exists(work))

    def test_auth_folder_removed(self):
        self.ok()
        self.mirror.fail["real"] = (1, "broke\n")
        self.bad("failed", "OCP_MIRROR_FAILED", "--source", self.folder("s1"))
        self.mirror.fail["dry"] = (1, "broke\n")
        self.bad("refused", "OCP_MIRROR_FAILED", "--source", self.folder("s2"))
        self.assertEqual(len(self.store.authfolders), 3)
        for folder in self.store.authfolders:
            self.assertFalse(os.path.exists(folder), folder)

    def test_auth_file_reaches_oc_mirror_as_a_path(self):
        seen = []

        def run(argv, **kw):
            path = argv[argv.index("--authfile") + 1]
            seen.append((path, os.stat(path).st_mode & 0o777))
            self.assertNotIn(self.PASSWORD, " ".join(argv))
            return self.mirror(argv, **kw)

        self.ok(run=run)
        self.assertEqual([mode for _, mode in seen], [0o600, 0o600])
        self.assertEqual(seen[0][0], seen[1][0])


    # ---- an operator's Ctrl-C and a journal fault -----------------------------------------------------------------

    def interrupting(self, when):
        """A `run` that raises KeyboardInterrupt on the `when` run, and acts as oc-mirror on the other."""
        def run(argv, **kw):
            if ("--dry-run" in argv) == (when == "dry"):
                self.mirror.events.append(("mirror", when))
                raise KeyboardInterrupt()
            return self.mirror(argv, **kw)
        return run

    def one_record(self, text):
        lines = text.strip().splitlines()
        self.assertEqual(len([line for line in lines if line.startswith("{")]), 1, text)
        self.assertTrue(lines[-1].startswith("{"))

    def test_interrupt_in_the_real_run_puts_tags_back_and_cleans_up(self):
        repo, old = self.move_a_tag()
        moved = self.mirror.hook

        def move_then_interrupt(kind, src):
            moved(kind, src)
            if kind == "real":
                raise KeyboardInterrupt()

        self.mirror.hook = move_then_interrupt
        record, text = self.bad("failed", "OCP_MIRROR_FAILED")
        self.assertEqual(record["message"], "interrupted")
        self.assertEqual(self.store.docker[repo]["v1"][1], old)
        self.assertFalse(os.path.exists(os.path.join(self.scratch, "ocp-load", self.BUNDLE)))
        self.assertEqual(len(self.store.authfolders), 1)
        self.assertFalse(os.path.exists(self.store.authfolders[0]))
        self.assertFalse(os.path.exists(self.marker()))
        self.one_record(text)

    def test_interrupt_before_the_push_is_refused_and_cleans_up(self):
        record, text = self.bad("refused", "STORE_DOWN", run=self.interrupting("dry"))
        self.assertEqual(record["message"], "interrupted")
        self.assertFalse(os.path.exists(os.path.join(self.scratch, "ocp-load", self.BUNDLE)))
        self.assertEqual(len(self.store.authfolders), 1)
        self.assertFalse(os.path.exists(self.store.authfolders[0]))
        self.assertEqual(self.store.writes, [])
        self.one_record(text)

    def test_interrupt_during_a_download_is_refused_and_cleans_up(self):
        def interrupted(path, dest):
            raise KeyboardInterrupt()

        self.store.get_raw = interrupted
        self.bad("refused", "STORE_DOWN")
        self.assertFalse(os.path.exists(os.path.join(self.scratch, "ocp-load", self.BUNDLE)))

    def test_a_journal_that_cannot_be_written_is_store_down(self):
        with open(os.path.join(self.state, "ocp-runs"), "w", encoding="utf-8") as fh:   # a file where the folder goes
            fh.write("x")
        record, _ = self.bad("refused", "STORE_DOWN")
        self.assertIn("journal", record["message"])
        self.assertEqual(self.mirror.calls, [])
        self.assertEqual(self.store.writes, [])


class FixedPathTests(unittest.TestCase):
    def test_main_never_takes_the_lock(self):
        with open(ol.__file__, encoding="utf-8") as fh:
            source = fh.read()
        for word in ("flock", "lockf", "fcntl"):
            self.assertNotIn(word, source)

    def test_the_two_fixed_paths_match_the_facts(self):
        facts = ocphelp.facts()
        self.assertEqual(ol.MAPPING_PATH, facts["mapping_path"])
        # The spike's glob names its catalog; the code's glob has a `*` there.
        self.assertEqual(ol.CATALOG_JSON_GLOB, facts["catalog_json_glob"].replace("redhat-operator-index", "*"))
        self.assertEqual(len(ocphelp.CATALOG_JSON_AT.split("/")), len(ol.CATALOG_JSON_GLOB.split("/")))


if __name__ == "__main__":
    unittest.main()
