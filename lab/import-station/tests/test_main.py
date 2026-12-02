"""Tests of `import_bundle.main` (P1-F7-S2, #159): the whole run, with a fake store. They prove the closure
request, the record, the exit codes, and that a failed run leaves the store as it was."""
import base64
import contextlib
import io
import json
import os
import ssl
import subprocess
import unittest

import closure_check
import fakes
import import_bundle as ib
import runhelp
import store as store_mod
import test_closure
from runhelp import NAME, OK, OLD_ALIAS, PASSWORD, RunCase

SPEC_FIELDS = {"event", "bundle", "manifest_sha256", "result", "code", "counts", "closure", "started",
               "finished", "host"}


def read(path):
    with open(path, "rb") as fh:
        return fh.read()


class MainTests(RunCase):
    def snapshot(self):
        return ib.snapshot(self.store, self.alias)

    # --- a good import -----------------------------------------------------------------------------------

    def test_a_good_import(self):
        self.make(images=runhelp.GITLAB_AND_ALMA)
        code, record, text = self.run_main()
        self.assertEqual(code, 0, text)
        self.assertEqual((record["result"], record["code"], record["closure"]), ("imported", None, "passed"))
        self.assertTrue(record["alias_changed"])
        self.assertIn("uri replace", read(self.alias).decode())
        self.assertTrue(os.path.exists(os.path.join(self.state, "imported", NAME + ".json")))
        self.assertTrue(os.path.exists(os.path.join(self.state, "alias-check.txt")))
        self.assertEqual(self.store.docker["almalinux-bootc-10.3"]["stable"][1],
                         self.store.docker["almalinux-bootc-10.3"]["10.3-2026.02"][1])

    def test_progress_lines_come_before_the_one_final_json_line(self):
        self.make()
        _, record, text = self.run_main()
        lines = text.splitlines()
        self.assertEqual(json.loads(lines[-1]), record)
        for line in lines[:-1]:
            with self.assertRaises(ValueError):
                json.loads(line)
        self.assertIn("CLOSURE " + NAME, lines)

    def test_record_fields(self):
        self.make()
        plan = self.plan()
        _, record, _ = self.run_main()
        self.assertTrue(SPEC_FIELDS <= set(record), SPEC_FIELDS - set(record))
        self.assertEqual(record["event"], "import")
        self.assertEqual(record["bundle"], NAME)
        self.assertEqual(record["manifest_sha256"], plan.manifest_sha256)
        self.assertEqual(record["result"], "imported")
        self.assertEqual(set(record["counts"]), {"files", "repos", "rpms", "images", "raw", "ocp"})
        self.assertEqual(record["counts"], plan.counts)
        self.assertEqual(record["host"], runhelp.HOST)
        self.assertRegex(record["started"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertRegex(record["finished"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertLessEqual(record["started"], record["finished"])

    def test_record_for_a_refusal_has_the_path(self):
        self.make(alter="raw/test-raw/x.txt")
        code, record, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual((record["result"], record["code"]), ("refused", "HASH_MISMATCH"))
        self.assertIn("x.txt", record["path"])
        self.assertTrue(SPEC_FIELDS <= set(record))
        self.assertEqual(record["bundle"], NAME)
        self.assertEqual(self.store.writes, [])

    def test_no_bundle_is_a_refusal_with_no_bundle_name(self):
        self.make()
        os.remove(os.path.join(self.media, "MEDIA-ID"))
        code, record, _ = self.run_main()
        self.assertEqual((code, record["result"], record["code"], record["bundle"]), (1, "refused", "NO_BUNDLE", None))

    def test_already_imported_exits_0_and_writes_nothing(self):
        self.make()
        self.assertEqual(self.run_main()[0], 0)
        self.store.writes.clear()
        alias = read(self.alias)
        code, record, text = self.run_main(reply=None)
        self.assertEqual(code, 0, text)
        self.assertEqual(record["result"], "already-imported")
        self.assertEqual(self.store.writes, [])
        self.assertEqual(read(self.alias), alias)
        self.assertNotIn("CLOSURE", text)
        self.assertEqual(record["counts"], self.plan().counts)

    # --- the closure request -------------------------------------------------------------------------------

    def test_closure_request_protocol(self):
        self.make()
        seen = []
        self.run_main(on_request=lambda: seen.append(os.path.exists(self.reply_path())))
        self.assertEqual(seen, [False], "the request is printed before any reply exists")
        self.assertEqual(len(self.requests_seen), 1)
        self.assertIn("\nCLOSURE %s\n" % NAME, "\n" + self.requests_seen[0])
        self.assertFalse(os.path.exists(self.reply_path()), "the reply file is deleted after it is read")

    def test_a_stale_reply_is_not_used(self):
        self.make()
        self.write_reply(OK)  # left by an earlier run
        code, record, _ = self.run_main(reply={"ok": False, "problems": ["dnf said no"]})
        self.assertEqual((code, record["code"]), (1, "NOT_CLOSED"))

    def test_a_long_dnf_failure_reaches_the_record_with_the_missing_capability(self):
        """From dnf's text, through closure_check and the reply file, into the record's 200-character message."""
        out, err = test_closure.dnf_noise()

        def run(argv, **kwargs):
            if argv[0] == "rpm":
                return subprocess.CompletedProcess(argv, 0, "pkg-a\n", "")
            return subprocess.CompletedProcess(argv, 1, out, err)

        media = test_closure.make_media(self)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            closure_check.main([media, test_closure.BUNDLE, test_closure.STORE, test_closure.CA,
                                test_closure.make_scratch(self)[1]], run=run)
        reply = json.loads(buffer.getvalue().splitlines()[-1])
        self.assertIs(reply["ok"], False)
        self.make()
        code, record, _ = self.run_main(reply=reply)
        self.assertEqual((code, record["code"]), (1, "NOT_CLOSED"))
        self.assertLessEqual(len(record["message"]), ib.LABEL_MAX)
        self.assertIn("libfoo.so.1", record["message"])
        self.assertTrue(record["message"].endswith(test_closure.CAPABILITY_LINE), record["message"])

    def test_not_closed_rolls_back(self):
        self.make(images=runhelp.GITLAB_AND_ALMA)
        before = self.snapshot()
        code, record, _ = self.run_main(reply={"ok": False, "problems": ["nothing provides missing-dep\nneeded by pkg-c"]})
        self.assertEqual(code, 1)
        self.assertEqual((record["result"], record["code"], record["closure"]), ("failed", "NOT_CLOSED", "failed"))
        self.assertIn("missing-dep", record["path"] + record.get("message", ""))
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(os.path.exists(os.path.join(self.state, "imported", NAME + ".json")))
        self.assertEqual(read(self.alias), OLD_ALIAS.encode())

    def test_stable_moves_only_after_ok(self):
        self.make(images=runhelp.GITLAB_AND_ALMA)
        self.seed_image("almalinux-bootc-10.3", "stable", "sha256:" + "ab" * 32)
        self.run_main(reply={"ok": False, "problems": ["no"]})
        self.assertEqual([w for w in self.store.writes if w[0] == "tag"], [], "no tag moved before a good closure")
        self.assertEqual(self.store.docker["almalinux-bootc-10.3"]["stable"][1], "sha256:" + "ab" * 32)
        self.store.writes.clear()
        self.run_main(reply=OK)
        self.assertTrue([w for w in self.store.writes if w[0] == "tag" and w[2] == "stable"])

    def test_the_first_problem_is_cleaned_and_cut(self):
        self.make()
        long = "bad\x1b[31m" + "x" * 500
        _, record, _ = self.run_main(reply={"ok": False, "problems": [long, "second"]})
        self.assertEqual(record["code"], "NOT_CLOSED")
        text = record["path"] + record["message"]
        self.assertNotIn("\x1b", text)
        self.assertLessEqual(len(record["message"]), ib.LABEL_MAX)
        self.assertNotIn("second", text)

    def test_bad_replies_are_not_closed(self):
        for what, reply in (("not json", "this is not json"), ("a list", "[1, 2]"), ("no ok", {"problems": []}),
                            ("ok is a string", {"ok": "true", "problems": []}), ("ok is 1", {"ok": 1}),
                            ("not ok with no problems", {"ok": False, "problems": []}), ("empty", "")):
            with self.subTest(what):
                self.setUp()
                self.make()
                before = self.snapshot()
                code, record, _ = self.run_main(reply=reply)
                self.assertEqual((code, record["code"]), (1, "NOT_CLOSED"))
                self.assertEqual(self.snapshot(), before)
                self.assertFalse(os.path.exists(self.reply_path()))

    def test_a_reply_that_is_not_in_the_expected_shape_does_not_crash(self):
        self.make()
        code, record, _ = self.run_main(reply={"ok": False, "problems": "a string"})
        self.assertEqual((code, record["code"]), (1, "NOT_CLOSED"))

    def test_no_reply_in_30_minutes_is_not_closed(self):
        self.make()
        before = self.snapshot()
        clock = runhelp.Clock()
        code, record, _ = self.run_main(reply=None, clock=clock)
        self.assertEqual((code, record["code"]), (1, "NOT_CLOSED"))
        self.assertIn("1800", record["message"])
        self.assertGreaterEqual(clock.now, 1800)
        self.assertLess(clock.now, 1800 + 60)
        self.assertEqual(self.snapshot(), before)

    # --- failures at every step roll back ------------------------------------------------------------------

    def test_load_fails_on_third_write_rolls_back(self):
        self.make(images=runhelp.GITLAB_AND_ALMA)
        before = self.snapshot()
        self.store.fail_on = 3
        code, record, _ = self.run_main()
        self.assertEqual((code, record["result"], record["code"]), (1, "failed", "LOAD_FAILED"))
        self.assertEqual(self.snapshot(), before)
        deleted = [w for w in self.store.writes if w[0] == "delete_asset"]
        self.assertEqual(len(deleted), 2, "the two files written before the failure were deleted by id")
        self.assertEqual(record["closure"], "skipped")

    def test_a_load_that_fails_on_an_image_rolls_back(self):
        self.make(images=runhelp.GITLAB_AND_ALMA)
        before = self.snapshot()
        count = len(self.plan().files)
        self.store.fail_on = count + 2  # the second image copy
        code, record, _ = self.run_main()
        self.assertEqual((code, record["code"]), (1, "LOAD_FAILED"))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual([w for w in self.store.writes if w[0] == "delete_component"].__len__(), 1)

    def test_commit_fails_on_tag_rolls_back(self):
        self.make()
        old = "sha256:" + "ab" * 32
        self.seed_image("test-oci", "v1.0.0", old)
        self.seed_image("test-oci", "stable", old)
        before = self.snapshot()
        calls = []

        def hook(what):
            if what[0] == "tag":
                calls.append(what)
                if len(calls) == 3:
                    raise OSError("the registry refused the third tag")

        self.store.on_write = hook
        code, record, _ = self.run_main()
        self.assertEqual((code, record["result"], record["code"]), (1, "failed", "COMMIT_FAILED"))
        self.assertEqual(len(calls) >= 3, True)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.store.docker["test-oci"]["v1.0.0"][1], old, "the moved tag went back")
        self.assertEqual(read(self.alias), OLD_ALIAS.encode())
        self.assertEqual(record["closure"], "passed")

    def test_commit_fails_after_the_alias_is_written_and_the_alias_goes_back_in_place(self):
        self.make()
        before = self.snapshot()
        inode = os.stat(self.alias).st_ino
        with open(os.path.join(self.state, "imported"), "w") as fh:  # the record can't be written
            fh.write("x")
        code, record, _ = self.run_main()
        self.assertEqual((code, record["code"]), (1, "COMMIT_FAILED"))
        self.assertEqual(read(self.alias), OLD_ALIAS.encode())
        self.assertEqual(os.stat(self.alias).st_ino, inode)
        self.assertEqual(self.snapshot(), before)

    def test_rollback_incomplete_is_loud(self):
        self.make()
        before = self.snapshot()
        refused = []

        def hook(what):
            if what[0] == "delete_asset" and not refused:
                refused.append(what)
                raise OSError("the store refused the delete")

        self.store.on_write = hook
        code, record, text = self.run_main(reply={"ok": False, "problems": ["nope"]})
        self.assertEqual(code, 1)
        self.assertEqual((record["result"], record["code"]), ("failed", "ROLLBACK_INCOMPLETE"))
        self.assertEqual(record["cause"], "NOT_CLOSED")
        self.assertIn(refused[0][1], record["message"])
        self.assertNotEqual(self.snapshot(), before)
        self.assertIn("ROLLBACK_INCOMPLETE", text)

    def test_a_pre_existing_file_in_the_way_is_not_deleted_by_the_rollback(self):
        self.make()
        place = "bundles/%s/BUNDLE.md" % NAME
        self.store.raw[place] = ("theirs-1", "e" * 64)  # somebody else's, at a path this run wants
        original = self.store.put_raw

        def put_raw(path, fileobj, expect):  # the real store answers a taken path with a 409
            if path == place:
                err = ib.BundleError("LOAD_FAILED", path, "the path already holds a file")
                err.refused = True
                raise err
            return original(path, fileobj, expect)

        self.store.put_raw = put_raw
        before = self.snapshot()
        code, record, _ = self.run_main()
        self.assertEqual((code, record["code"]), (1, "LOAD_FAILED"))
        self.assertEqual(self.store.raw[place], ("theirs-1", "e" * 64))
        self.assertEqual(self.snapshot(), before)
        self.assertNotIn(("delete_asset", "theirs-1"), self.store.writes)

    def test_an_unexpected_error_in_a_step_still_rolls_back(self):
        self.make()
        before = self.snapshot()

        def boom():
            raise RuntimeError("surprise")

        code, record, _ = self.run_main(on_request=boom)
        self.assertEqual(code, 1)
        self.assertEqual(record["result"], "failed")
        self.assertEqual(self.snapshot(), before)

    # --- the password ----------------------------------------------------------------------------------------

    def real_store(self, nexus):
        ctx = ssl.create_default_context()
        return store_mod.Store(runhelp.STORE_URL, runhelp.REGISTRY, "import", self.password_file, self.ca_dir,
                               self.scratch, str(10 ** 12), urlopen=nexus, run=fakes.FakeSkopeo(), ssl_context=ctx,
                               sleep=lambda s: None)

    def test_the_real_store_runs_a_whole_import_and_a_whole_rollback(self):
        self.make(images=[])
        nexus = fakes.FakeNexus()
        store = self.real_store(nexus)
        before = ib.snapshot(store, self.alias)
        code, record, text = self.run_main(store=store, reply={"ok": False, "problems": ["nope"]})
        self.assertEqual((code, record["code"]), (1, "NOT_CLOSED"), text)
        self.assertEqual(ib.snapshot(store, self.alias), before)
        self.assertEqual(nexus.assets, {})
        self.assertTrue([d for d in nexus.deleted if d[0] == "asset"])
        code, record, text = self.run_main(store=store)
        self.assertEqual((code, record["result"]), (0, "imported"), text)
        self.assertTrue(nexus.assets)

    def test_password_never_printed(self):
        outputs, requests = [], []
        for reply in (OK, {"ok": False, "problems": ["nope"]}):
            self.setUp()
            self.make(images=[])
            nexus = fakes.FakeNexus()
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                _, record, text = self.run_main(store=self.real_store(nexus), reply=reply)
            outputs += [text, err.getvalue(), json.dumps(record)]
            for top, _dirs, names in os.walk(self.state):
                for name in names:
                    outputs.append(read(os.path.join(top, name)).decode("utf-8", errors="replace"))
            requests += nexus.requests
        used = [headers for _, _, headers in requests if "Authorization" in headers]
        self.assertTrue(used, "the store was called with the password")
        encoded = base64.b64encode(("import:" + PASSWORD).encode()).decode()
        self.assertTrue(any(encoded in h["Authorization"] for h in used))
        for text in outputs:
            self.assertNotIn(PASSWORD, text)
            self.assertNotIn(encoded, text)


class MainWithArgumentsTests(RunCase):
    def test_the_store_is_built_from_the_arguments_and_the_environment(self):
        self.make()
        built = {}

        class Spy:
            def __init__(self, **kwargs):
                built.update(kwargs)
                raise ValueError("stop here")

        real = store_mod.Store
        store_mod.Store = Spy
        try:
            out = io.StringIO()
            code = ib.main(self.argv(), env={"SC_BLOBSTORE_FREE": "1234", "SC_HOST": "h"}, out=out)
        finally:
            store_mod.Store = real
        self.assertEqual(code, 1)
        self.assertEqual(built["url"], runhelp.STORE_URL)
        self.assertEqual(built["registry"], runhelp.REGISTRY)
        self.assertEqual(built["user"], "import")
        self.assertEqual(built["password_file"], self.password_file, "the file's path, never its content")
        self.assertEqual(built["blobstore_free"], "1234")
        self.assertEqual(built["ca_dir"], self.ca_dir)
        self.assertEqual(built["scratch_dir"], self.scratch)
        record = json.loads(out.getvalue().splitlines()[-1])
        self.assertEqual(record["code"], "STORE_DOWN")
        self.assertNotIn(PASSWORD, out.getvalue())


if __name__ == "__main__":
    unittest.main()
