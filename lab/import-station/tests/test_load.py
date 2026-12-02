import base64
import hashlib
import inspect
import io
import json
import os
import sys
import unittest
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fakes  # noqa: E402
import import_bundle as ib  # noqa: E402
import make_test_bundle as mtb  # noqa: E402
import store as store_mod  # noqa: E402

NAME = mtb.NAME
PASSWORD = "S3cret-pw!x9"
REGISTRY = "10.77.0.140:5000"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_lines(path):
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh.read().splitlines()]


class LoadCase(unittest.TestCase):
    def setUp(self):
        self.state = fakes.temp_dir(self)
        self.scratch = fakes.temp_dir(self)
        self.journal = os.path.join(fakes.temp_dir(self), "runs", NAME + "-1.json")
        self.store = fakes.FakeStore()

    def make(self, **kwargs):
        self.media, self.bundle = fakes.media_root(self, **kwargs)
        return self.bundle

    def plan(self):
        return ib.verify(self.bundle, self.store, self.state, self.scratch)

    def load(self, plan=None):
        return ib.load(plan or self.plan(), self.store, self.journal, sleep=lambda seconds: None)

    def refused(self, code, plan=None):
        with self.assertRaises(ib.BundleError) as ctx:
            self.load(plan)
        self.assertEqual(ctx.exception.code, code, str(ctx.exception))
        return ctx.exception


class LoadTests(LoadCase):
    def test_load_maps_paths(self):
        self.make()
        for rel in ("ocp/test-ocp/mirror_000001.tar", "ocp/test-ocp/isc.yaml"):
            path = os.path.join(self.bundle, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(rel.encode())
        mtb.sign(self.bundle)
        self.load()
        expect = {}
        for top, _, names in os.walk(self.bundle):
            for name in names:
                rel = os.path.relpath(os.path.join(top, name), self.bundle).replace(os.sep, "/")
                if rel.startswith("images/"):
                    continue
                head, _, rest = rel.partition("/")
                if head == "repos":
                    place = "repos/%s/%s" % (NAME, rest)
                elif head == "raw":
                    place = "raw/%s/%s" % (NAME, rest)
                elif head == "ocp":
                    place = "ocp/%s/%s" % (NAME, rest)
                else:
                    place = "bundles/%s/%s" % (NAME, rel)
                expect[place] = os.path.join(self.bundle, *rel.split("/"))
        self.assertEqual(set(self.store.raw), set(expect))
        for place, path in expect.items():
            with open(path, "rb") as fh:
                self.assertEqual(self.store.raw[place][1], sha(fh.read()), place)
        for want in ("ocp/%s/test-ocp/mirror_000001.tar" % NAME, "repos/%s/test-rpm/repodata/repomd.xml" % NAME,
                     "raw/%s/gpg-keys/test-rpm.asc" % NAME, "bundles/%s/BUNDLE-MANIFEST" % NAME,
                     "bundles/%s/proofs/dnf-read-test-rpm.txt" % NAME, "bundles/%s/resolved.yaml" % NAME):
            self.assertIn(want, self.store.raw)
        self.assertEqual(sum(1 for p in self.store.raw if "/vetting/" in p) > 0, True)

    def test_raw_goes_first_then_images_in_lock_order(self):
        self.make()
        result = self.load()
        kinds = [w[0] for w in self.store.writes]
        self.assertEqual(kinds, ["raw"] * kinds.count("raw") + ["image"] * kinds.count("image"))
        self.assertEqual([r["staging"] for r in result["staged"]],
                         ["import-%s-%d" % (NAME, n) for n in range(1, len(result["staged"]) + 1)])
        self.assertEqual(sorted(r["catalog"] for r in result["staged"]), ["test-docker", "test-oci"])
        self.assertEqual(set(result["raw"]), set(self.store.raw))
        self.assertEqual(result["raw"]["bundles/%s/BUNDLE-MANIFEST" % NAME],
                         self.store.raw["bundles/%s/BUNDLE-MANIFEST" % NAME][0])

    def test_images_staged_not_final(self):
        self.make()
        old = ("component-old", "sha256:" + "11" * 32)
        self.store.docker["test-oci"] = {"v1.0.0": old, "stable": old}
        plan = self.plan()
        before = {r: dict(t) for r, t in self.store.docker.items()}
        result = self.load(plan)
        for repo, tags in before.items():
            for tag, value in tags.items():
                self.assertEqual(self.store.docker[repo][tag], value, "a final tag moved")
        for row in result["staged"]:
            self.assertTrue(row["staging"].startswith("import-"))
            self.assertIn(row["staging"], self.store.docker[row["repo"]])
            self.assertNotIn(row["tag"], self.store.docker[row["repo"]] if row["repo"] == "test-docker" else {})
            self.assertEqual(row["digest"], self.store.docker[row["repo"]][row["staging"]][1])
        self.assertFalse([w for w in self.store.writes if w[0] == "tag"])
        self.assertEqual({w[2] for w in self.store.writes if w[0] == "image"},
                         {"import-%s-1" % NAME, "import-%s-2" % NAME})

    def test_journal_written_before_each_write(self):
        self.make()
        seen = []

        def check(what):
            lines = read_lines(self.journal)
            last = lines[-1]
            self.assertEqual(last["state"], "intent", what)
            if what[0] == "raw":
                self.assertEqual((last["op"], last["path"]), ("raw", what[1]))
            else:
                self.assertEqual((last["op"], last["repo"], last["tag"]), ("image", what[1], what[2]))
            seen.append(what)

        self.store.on_write = check
        self.load()
        self.assertEqual(len(seen), len(self.store.writes))
        lines = read_lines(self.journal)
        self.assertEqual(lines[0]["op"], "load")
        done = [r for r in lines if r["state"] == "done" and r["op"] == "raw"]
        self.assertEqual({r["path"]: r["asset_id"] for r in done}, {p: v[0] for p, v in self.store.raw.items()})
        images = [r for r in lines if r["op"] == "image" and r["state"] == "done"]
        self.assertEqual(len(images), 2)
        self.assertTrue(all(r["component_id"] for r in images))
        self.assertEqual(lines[-1], {"op": "load", "state": "done"})

    def test_a_failed_write_leaves_the_journal(self):
        self.make()
        self.store.fail_on = 3
        err = self.refused("LOAD_FAILED")
        self.assertIn("write 3 failed", str(err))
        lines = read_lines(self.journal)
        self.assertEqual(lines[-1]["state"], "intent")  # the write that failed was announced first
        self.assertEqual(len([r for r in lines if r["op"] == "raw" and r["state"] == "done"]), 2)

    def test_a_failed_image_copy_is_load_failed(self):
        self.make()
        self.store.fail_on = len(self.plan().files) + 1
        self.refused("LOAD_FAILED")

    def test_change_after_verify_is_caught(self):
        self.make()
        plan = self.plan()
        with open(os.path.join(self.bundle, "raw", "test-raw", "x.txt"), "ab") as fh:
            fh.write(b"changed")
        err = self.refused("LOAD_FAILED", plan)
        self.assertIn("x.txt", err.path)
        done = [r for r in read_lines(self.journal) if r["state"] == "done" and r["op"] == "raw"]
        self.assertIn("raw/%s/test-raw/x.txt" % NAME, [r["path"] for r in done],
                      "the file was stored, so its id must be in the journal for the rollback")

    def test_change_to_an_image_after_verify_is_caught(self):
        self.make()
        plan = self.plan()
        other = self.make_other_archive(plan)
        os.replace(other, plan.images[0].archive)
        self.refused("LOAD_FAILED", plan)
        self.assertEqual(self.store.copies, [])

    def make_other_archive(self, plan):
        """A different valid archive of the same form as the plan's first image."""
        other = os.path.join(fakes.temp_dir(self), os.path.basename(plan.images[0].archive))
        mtb.write_image(other, plan.images[0].form, "another-seed")
        return other

    def test_a_link_in_place_of_a_file_after_verify_is_refused(self):
        self.make()
        plan = self.plan()
        path = os.path.join(self.bundle, "raw", "test-raw", "x.txt")
        os.replace(path, path + ".real")
        os.symlink(path + ".real", path)
        self.refused("LOAD_FAILED", plan)

    def test_readback_mismatch(self):
        self.make()
        self.store.corrupt["raw/%s/test-raw/x.txt" % NAME] = "0" * 64
        err = self.refused("READBACK_MISMATCH")
        self.assertIn("x.txt", err.path)

    def test_readback_finds_a_missing_file(self):
        self.make()
        original = self.store.list_raw

        def list_raw(prefix):
            return {p: v for p, v in original(prefix).items() if not p.endswith("x.txt")}

        self.store.list_raw = list_raw
        self.refused("READBACK_MISMATCH")

    def test_readback_mismatch_on_an_image(self):
        self.make()
        self.store.served[("test-oci", "import-%s-1" % NAME)] = "sha256:" + "22" * 32
        self.store.served[("test-docker", "import-%s-1" % NAME)] = "sha256:" + "22" * 32
        self.refused("READBACK_MISMATCH")

    def test_the_registry_digest_must_be_the_locks(self):
        self.make()
        self.store.copy_image = lambda *a: "sha256:" + "33" * 32
        self.refused("LOAD_FAILED")

    def test_an_old_staging_tag_is_refused_and_not_touched(self):
        self.make()
        self.store.docker["test-oci"] = {"import-%s-1" % NAME: ("c-x", "sha256:" + "44" * 32)}
        self.store.docker["test-docker"] = {"import-%s-1" % NAME: ("c-y", "sha256:" + "44" * 32)}
        self.refused("LOAD_FAILED")
        self.assertEqual([w for w in self.store.writes if w[0] == "image"], [])
        self.assertEqual(self.store.docker["test-oci"]["import-%s-1" % NAME][0], "c-x")

    def test_a_raw_path_that_is_taken_is_journaled_as_refused(self):
        self.make()
        original = self.store.put_raw

        def put_raw(path, fileobj, expect):
            if path.endswith("x.txt"):
                err = ib.BundleError("LOAD_FAILED", path, "the path already holds a file")
                err.refused = True
                raise err
            return original(path, fileobj, expect)

        self.store.put_raw = put_raw
        self.refused("LOAD_FAILED")
        mine = [r for r in read_lines(self.journal) if r["op"] == "raw" and r["path"].endswith("x.txt")]
        self.assertEqual([r["state"] for r in mine], ["intent", "refused"])
        self.assertNotIn("asset_id", mine[1], "an asset that is not ours must never get an id in the journal")

    def test_a_failure_that_may_have_written_has_no_terminal_line(self):
        self.make()
        original = self.store.put_raw

        def put_raw(path, fileobj, expect):
            if path.endswith("x.txt"):
                raise ib.BundleError("LOAD_FAILED", path, "the connection dropped")
            return original(path, fileobj, expect)

        self.store.put_raw = put_raw
        self.refused("LOAD_FAILED")
        mine = [r for r in read_lines(self.journal) if r["op"] == "raw" and r["path"].endswith("x.txt")]
        self.assertEqual([r["state"] for r in mine], ["intent"])

    def test_a_file_that_cannot_be_opened_is_not_announced(self):
        self.make()
        plan = self.plan()
        os.remove(os.path.join(self.bundle, "raw", "test-raw", "x.txt"))
        self.refused("LOAD_FAILED", plan)
        self.assertFalse([r for r in read_lines(self.journal) if r["op"] == "raw" and r["path"].endswith("x.txt")])

    def test_a_lagging_tag_search_is_waited_for(self):
        self.make()
        self.store.tag_lag = 2
        sleeps = []
        result = ib.load(self.plan(), self.store, self.journal, sleep=sleeps.append)
        self.assertEqual(len(result["staged"]), 2)
        self.assertEqual(sleeps, [ib.LAG_DELAY] * 4)
        done = [r for r in read_lines(self.journal) if r["op"] == "image" and r["state"] == "done"]
        self.assertEqual(len(done), 2)

    def test_a_tag_that_never_shows_is_load_failed_after_a_bounded_wait(self):
        self.make()
        self.store.tag_lag = 10 ** 6
        sleeps = []
        with self.assertRaises(ib.BundleError) as ctx:
            ib.load(self.plan(), self.store, self.journal, sleep=sleeps.append)
        self.assertEqual(ctx.exception.code, "LOAD_FAILED")
        self.assertEqual(len(sleeps), ib.LAG_TRIES - 1)
        self.assertLessEqual(sum(sleeps), 12)
        images = [r for r in read_lines(self.journal) if r["op"] == "image"]
        self.assertEqual([r["state"] for r in images], ["intent"], "may have written: no terminal line")

    def test_the_load_never_writes_before_verify_passes(self):
        self.make(alter="raw/test-raw/x.txt")
        with self.assertRaises(ib.BundleError):
            self.plan()
        self.assertEqual(self.store.writes, [])
        self.assertFalse(os.path.exists(self.journal))


class SnapshotTests(LoadCase):
    def test_snapshot_lists_raw_tags_and_the_alias(self):
        self.make()
        alias = os.path.join(fakes.temp_dir(self), "alias.caddy")
        with open(alias, "wb") as fh:
            fh.write(b"# alias\n")
        before = ib.snapshot(self.store, alias)
        self.assertEqual(before, {"raw": {}, "docker": {}, "alias": b"# alias\n"})
        self.load()
        after = ib.snapshot(self.store, alias)
        self.assertEqual(len(after["raw"]), len(self.store.raw))
        self.assertEqual(sorted(after["docker"]), ["test-docker", "test-oci"])
        self.assertNotEqual(before, after)
        self.assertEqual(ib.snapshot(self.store, alias), after)

    def test_snapshot_without_an_alias_file(self):
        self.assertIsNone(ib.snapshot(self.store, os.path.join(fakes.temp_dir(self), "none"))["alias"])

    def test_snapshot_ignores_ids(self):
        self.store.raw["raw/x"] = ("id-1", "ab" * 32)
        one = ib.snapshot(self.store, os.devnull)
        self.store.raw["raw/x"] = ("id-2", "ab" * 32)
        self.assertEqual(ib.snapshot(self.store, os.devnull), one)


class VerifyWithTheRealStoreRules(LoadCase):
    def test_a_bad_blobstore_figure_is_no_space_not_store_down(self):
        self.make()

        class Bad(fakes.FakeStore):
            def free_bytes(self):
                raise ib.BundleError("NO_SPACE", "", "SC_BLOBSTORE_FREE is missing or not a number")

        store = Bad()
        with self.assertRaises(ib.BundleError) as ctx:
            ib.verify(self.bundle, store, self.state, self.scratch)
        self.assertEqual(ctx.exception.code, "NO_SPACE")
        self.assertEqual(store.writes, [])

    def test_fake_store_has_every_public_call_of_the_real_one(self):
        real = {n for n, v in inspect.getmembers(store_mod.Store, inspect.isfunction) if not n.startswith("_")}
        fake = {n for n, v in inspect.getmembers(fakes.FakeStore, inspect.isfunction) if not n.startswith("_")}
        self.assertEqual(real - fake, {"find_raw"})  # `find_raw` is internal to `put_raw`


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.dir = fakes.temp_dir(self)
        self.scratch = os.path.join(self.dir, "scratch")
        os.mkdir(self.scratch)
        self.ca = os.path.join(self.dir, "ca")
        os.mkdir(self.ca)
        self.pw = os.path.join(self.dir, "pw")
        with open(self.pw, "w", encoding="utf-8") as fh:
            fh.write(PASSWORD + "\n")
        self.nexus = fakes.FakeNexus()
        self.run = fakes.FakeSkopeo()

    def store(self, free=10 ** 9, **kwargs):
        args = dict(url="https://10.77.0.140/", registry=REGISTRY, user="import", password_file=self.pw,
                    ca_dir=self.ca, scratch_dir=self.scratch, blobstore_free=free,
                    urlopen=self.nexus, run=self.run, ssl_context=object())
        args.update(kwargs)
        return store_mod.Store(**args)

    def put(self, store, path, data):
        return store.put_raw(path, io.BytesIO(data), sha(data))


class RawTests(StoreCase):
    def test_plus_tilde_caret_names(self):
        store = self.store()
        asset_id = self.put(store, "repos/b/test-rpm/Packages/a+b~c^d.rpm", b"rpm")
        method, url, _ = [r for r in self.nexus.requests if r[0] == "PUT"][0]
        self.assertTrue(url.endswith("/repos/b/test-rpm/Packages/a%2Bb~c%5Ed.rpm"), url)
        self.assertEqual(url.split("/repository/")[0], "https://10.77.0.140")
        self.assertIn("/repos/b/test-rpm/Packages/a+b~c^d.rpm", self.nexus.assets)
        listed = store.list_raw("repos/b/")
        self.assertEqual(listed, {"repos/b/test-rpm/Packages/a+b~c^d.rpm": (asset_id, sha(b"rpm"))})
        self.assertEqual(store.find_raw("repos/b/test-rpm/Packages/a+b~c^d.rpm"), asset_id)

    def test_put_returns_the_asset_id_from_the_search(self):
        store = self.store()
        self.put(store, "raw/b/one", b"1")
        asset_id = self.put(store, "raw/b/two", b"2")
        self.assertEqual(asset_id, self.nexus.assets["/raw/b/two"][0])

    def test_hash_mismatch_is_load_failed_and_carries_the_id(self):
        store = self.store()
        with self.assertRaises(ib.BundleError) as ctx:
            store.put_raw("raw/b/x", io.BytesIO(b"data"), sha(b"other"))
        self.assertEqual(ctx.exception.code, "LOAD_FAILED")
        self.assertEqual(ctx.exception.asset_id, self.nexus.assets["/raw/b/x"][0])

    def test_a_file_that_grew_is_load_failed(self):
        class Grows(io.BytesIO):
            def tell(self):
                here = super().tell()
                return here - 1 if here == len(self.getvalue()) else here

        store = self.store()
        with self.assertRaises(ib.BundleError) as ctx:
            store.put_raw("raw/b/x", Grows(b"abcd"), sha(b"abc"))
        self.assertEqual(ctx.exception.code, "LOAD_FAILED")

    def test_http_409_is_load_failed_refused_with_no_id(self):
        store = self.store()
        self.put(store, "raw/b/x", b"1")
        with self.assertRaises(ib.BundleError) as ctx:
            self.put(store, "raw/b/x", b"1")
        self.assertEqual(ctx.exception.code, "LOAD_FAILED")
        self.assertIn("already holds", ctx.exception.message)
        self.assertIsNone(getattr(ctx.exception, "asset_id", None))
        self.assertTrue(ctx.exception.refused)

    def test_a_4xx_is_refused_and_a_5xx_or_a_dead_connection_is_not(self):
        for status, refused in ((401, True), (403, True), (413, True), (500, False), (502, False), (503, False)):
            self.nexus.put_status = status
            with self.assertRaises(ib.BundleError, msg=str(status)) as ctx:
                self.put(self.store(), "raw/b/x", b"1")
            self.assertEqual(ctx.exception.code, "LOAD_FAILED")
            self.assertIs(getattr(ctx.exception, "refused", False), refused, status)
        self.nexus.put_status = None
        self.nexus.hang_up = True
        with self.assertRaises(ib.BundleError) as ctx:
            self.put(self.store(), "raw/b/x", b"1")
        self.assertEqual(ctx.exception.code, "LOAD_FAILED")
        self.assertFalse(getattr(ctx.exception, "refused", False), "the request may have got through")

    def test_a_missing_password_file_on_a_put_is_refused_nothing_was_sent(self):
        with self.assertRaises(ib.BundleError) as ctx:
            self.put(self.store(password_file=os.path.join(self.dir, "nope")), "raw/b/x", b"1")
        self.assertTrue(ctx.exception.refused)
        self.assertEqual(self.nexus.requests, [])

    def test_the_status_is_a_field_of_the_error(self):
        self.nexus.put_status = 418
        with self.assertRaises(store_mod.StoreError) as ctx:
            self.store()._call("PUT", "https://10.77.0.140/repository/raw-hosted/x", (201,))
        self.assertEqual(ctx.exception.status, 418)
        self.nexus.hang_up = True
        with self.assertRaises(store_mod.StoreError) as ctx:
            self.store()._call("GET", "https://10.77.0.140/x", (200,))
        self.assertIsNone(ctx.exception.status)

    def test_a_dead_connection_is_load_failed(self):
        self.nexus.hang_up = True
        with self.assertRaises(ib.BundleError) as ctx:
            self.put(self.store(), "raw/b/x", b"1")
        self.assertEqual(ctx.exception.code, "LOAD_FAILED")

    def test_a_lagging_search_is_waited_for_after_a_put(self):
        sleeps = []
        store = self.store(sleep=sleeps.append)
        self.nexus.search_lag = 2   # two empty answers: one lookup attempt (two name variants)
        asset_id = self.put(store, "raw/b/x", b"1")
        self.assertEqual(asset_id, self.nexus.assets["/raw/b/x"][0])
        self.assertEqual(sleeps, [ib.LAG_DELAY])

    def test_a_search_that_never_shows_the_file_is_load_failed_after_a_bounded_wait(self):
        sleeps = []
        store = self.store(sleep=sleeps.append)
        self.nexus.search_lag = 10 ** 6
        with self.assertRaises(ib.BundleError) as ctx:
            self.put(store, "raw/b/x", b"1")
        self.assertEqual(ctx.exception.code, "LOAD_FAILED")
        self.assertFalse(getattr(ctx.exception, "refused", False), "the file is stored, so this is not a refusal")
        self.assertEqual(len(sleeps), ib.LAG_TRIES - 1)
        self.assertLessEqual(sum(sleeps), 12)

    def test_find_raw_does_not_wait_unless_asked(self):
        sleeps = []
        store = self.store(sleep=sleeps.append)
        self.assertIsNone(store.find_raw("raw/b/none"))
        self.assertEqual(sleeps, [])

    def test_list_raw_pages_and_filters_by_prefix(self):
        store = self.store()
        for n in range(5):
            self.put(store, "repos/b/f%d" % n, b"x%d" % n)
        self.put(store, "repos/other/f", b"y")
        self.put(store, "raw/b/g", b"z")
        self.assertEqual(sorted(store.list_raw("repos/b/")), ["repos/b/f%d" % n for n in range(5)])
        self.assertEqual(len(store.list_raw("")), 7)
        self.assertEqual(store.list_raw("nothing/"), {})
        self.assertTrue(any("continuationToken" in r[1] for r in self.nexus.requests))

    def test_delete_asset_by_id_and_a_gone_asset_is_fine(self):
        store = self.store()
        asset_id = self.put(store, "raw/b/x", b"1")
        store.delete_asset(asset_id)
        store.delete_asset(asset_id)
        self.assertEqual(self.nexus.deleted, [("asset", asset_id)] * 2)
        self.assertEqual(self.nexus.assets, {})
        urls = [r[1] for r in self.nexus.requests if r[0] == "DELETE"]
        self.assertTrue(all(u.endswith("/service/rest/v1/assets/" + asset_id) for u in urls))


class HealthTests(StoreCase):
    def test_ping(self):
        self.store().ping()
        self.nexus.writable = False
        with self.assertRaises(store_mod.StoreError):
            self.store().ping()

    def test_ping_when_the_store_is_down(self):
        self.nexus.hang_up = True
        with self.assertRaises(store_mod.StoreError):
            self.store().ping()

    def test_ping_refuses_a_login_the_store_refuses(self):
        def refuse(req, context=None, timeout=None):
            if "search/assets" in req.full_url:
                self.nexus._fail(req.full_url, 401)
            return self.nexus(req, context=context, timeout=timeout)

        with self.assertRaises(store_mod.StoreError) as ctx:
            self.store(urlopen=refuse).ping()
        self.assertIn("401", str(ctx.exception))

    def test_free_bytes(self):
        self.assertEqual(self.store(free=12345).free_bytes(), 12345)
        self.assertEqual(self.store(free="12345").free_bytes(), 12345)
        self.assertEqual(self.store(free=0).free_bytes(), 0)

    def test_a_missing_or_bad_blobstore_figure_is_no_space(self):
        for bad in (None, "", "abc", "-5", "12.5", -1, 1.5, True, [], "١٢"):
            with self.assertRaises(ib.BundleError, msg=repr(bad)) as ctx:
                self.store(free=bad).free_bytes()
            self.assertEqual(ctx.exception.code, "NO_SPACE", repr(bad))

    def test_the_registry_is_never_loopback(self):
        for bad in ("127.0.0.1:5000", "localhost:5000", "[::1]:5000", "127.1.2.3:5000"):
            with self.assertRaises(ValueError, msg=bad):
                self.store(registry=bad)
        self.store(registry="10.77.0.140:5000")

    def test_a_ca_folder_with_no_certificate_is_an_error(self):
        with self.assertRaises(store_mod.StoreError):
            self.store(ssl_context=None).ping()

    def test_a_ca_file_that_is_not_a_certificate_is_an_error(self):
        with open(os.path.join(self.ca, "bad.crt"), "w") as fh:
            fh.write("not a certificate")
        with self.assertRaises(store_mod.StoreError):
            self.store(ssl_context=None).ping()


class ImageReadTests(StoreCase):
    def component(self, name, version, digest):
        return {"id": "c-%s-%s" % (name, version), "name": name, "version": version,
                "assets": [{"path": "v2/%s/blobs/sha256:00" % name, "checksum": {"sha256": "00" * 32}},
                           {"path": "v2/%s/manifests/%s" % (name, version), "checksum": {"sha256": digest}}]}

    def test_tags_and_repos(self):
        self.nexus.components = [self.component("a", "v1", "aa" * 32), self.component("a", "v2", "bb" * 32),
                                 self.component("ab", "v1", "cc" * 32), self.component("b", "stable", "dd" * 32)]
        store = self.store()
        self.assertEqual(store.tags("a"), {"v1": ("c-a-v1", "sha256:" + "aa" * 32),
                                           "v2": ("c-a-v2", "sha256:" + "bb" * 32)})
        self.assertEqual(store.tags("nothing"), {})
        self.assertEqual(store.docker_repos(), ["a", "ab", "b"])

    def test_a_component_with_no_manifest_asset_is_an_error(self):
        self.nexus.components = [{"id": "c1", "name": "a", "version": "v1", "assets": []}]
        with self.assertRaises(store_mod.StoreError):
            self.store().tags("a")

    def test_delete_component_by_id(self):
        self.store().delete_component("c-9")
        self.assertEqual(self.nexus.deleted, [("component", "c-9")])

    def test_image_digest_hashes_the_manifest_bytes(self):
        self.nexus.manifests[("test-oci", "stage")] = b'{"schemaVersion": 2}'
        self.assertEqual(self.store().image_digest("test-oci", "stage"), "sha256:" + sha(b'{"schemaVersion": 2}'))
        url = [r for r in self.nexus.requests if "/v2/" in r[1]][0]
        self.assertEqual(url[1], "https://%s/v2/test-oci/manifests/stage" % REGISTRY)
        self.assertIn("application/vnd.oci.image.manifest.v1+json", url[2]["Accept"])


class SkopeoTests(StoreCase):
    def images(self):
        self.media, self.bundle = fakes.media_root(self)
        plan = ib.verify(self.bundle, fakes.FakeStore(), fakes.temp_dir(self), self.scratch)
        return {i.form: i for i in plan.images}

    def test_oci_copy_command(self):
        image = self.images()["oci"]
        digest = self.store().copy_image(image.archive, "oci", "test-oci", "import-x-1")
        self.assertEqual(digest, image.digest)
        argv = self.run.calls[0][0]
        self.assertEqual(argv[:3], ["skopeo", "copy", "--preserve-digests"])
        self.assertEqual(argv[-2:], ["oci-archive:" + image.archive, "docker://%s/test-oci:import-x-1" % REGISTRY])
        self.assertEqual(argv[argv.index("--dest-cert-dir") + 1], self.ca)

    def test_docker_v2_loaded_from_dir(self):
        image = self.images()["docker-v2"]
        digest = self.store().copy_image(image.archive, "docker-v2", "test-docker", "import-x-2")
        self.assertEqual(digest, image.digest)
        source = self.run.calls[0][0][-2]
        self.assertTrue(source.startswith("dir:" + self.scratch + os.sep), source)
        self.assertIn("manifest.json", self.run.seen[0]["listing"])
        self.assertEqual(os.listdir(self.scratch), [], "the unpacked folder and the auth file must be gone")

    def test_docker_v2_scratch_is_removed_after_an_error(self):
        image = self.images()["docker-v2"]
        self.run.fail = True
        with self.assertRaises(store_mod.StoreError):
            self.store().copy_image(image.archive, "docker-v2", "test-docker", "import-x-2")
        self.assertTrue(os.path.isdir(self.run.seen[0]["folder"]) is False)
        self.assertEqual(os.listdir(self.scratch), [])

    def test_a_bad_dir_tar_is_an_error_and_leaves_nothing(self):
        bad = os.path.join(fakes.temp_dir(self), "x.dir.tar")
        with open(bad, "wb") as fh:
            fh.write(b"not a tar")
        with self.assertRaises(store_mod.StoreError):
            self.store().copy_image(bad, "docker-v2", "r", "t")
        self.assertEqual(self.run.calls, [])
        self.assertEqual(os.listdir(self.scratch), [])

    def test_a_failed_copy_names_the_exit_code_and_cleans_up(self):
        image = self.images()["oci"]
        self.run.fail = True
        with self.assertRaises(store_mod.StoreError) as ctx:
            self.store().copy_image(image.archive, "oci", "test-oci", "t")
        self.assertIn("failed with 1", str(ctx.exception))
        self.assertEqual(os.listdir(self.scratch), [])

    def test_a_missing_skopeo_is_an_error(self):
        image = self.images()["oci"]

        def run(argv, **kwargs):
            raise FileNotFoundError("skopeo")

        with self.assertRaises(store_mod.StoreError):
            self.store(run=run).copy_image(image.archive, "oci", "test-oci", "t")
        self.assertEqual(os.listdir(self.scratch), [])

    def test_tag_image_is_a_same_registry_copy(self):
        digest = "sha256:" + "ab" * 32
        self.store().tag_image("test-oci", digest, "stable")
        argv = self.run.calls[0][0]
        self.assertEqual(argv[-2:], ["docker://%s/test-oci@%s" % (REGISTRY, digest),
                                     "docker://%s/test-oci:stable" % REGISTRY])
        self.assertIn("--preserve-digests", argv)
        self.assertIn("--src-authfile", argv)
        self.assertIn("--src-cert-dir", argv)
        self.assertEqual(os.listdir(self.scratch), [])

    def test_an_unknown_form_is_an_error(self):
        with self.assertRaises(store_mod.StoreError):
            self.store().copy_image("/x", "zip", "r", "t")
        self.assertEqual(os.listdir(self.scratch), [])


class PasswordTests(StoreCase):
    def test_password_never_in_argv(self):
        media, bundle = fakes.media_root(self)
        plan = ib.verify(bundle, fakes.FakeStore(), fakes.temp_dir(self), self.scratch)
        images = {i.form: i for i in plan.images}
        store = self.store()
        store.ping()
        self.put(store, "raw/b/x", b"1")
        store.list_raw("raw/")
        store.copy_image(images["oci"].archive, "oci", "test-oci", "t1")
        store.copy_image(images["docker-v2"].archive, "docker-v2", "test-docker", "t2")
        store.tag_image("test-oci", images["oci"].digest, "stable")
        self.assertEqual(len(self.run.calls), 3)
        for argv, kwargs in self.run.calls:
            for part in argv:
                self.assertNotIn(PASSWORD, part)
                self.assertNotIn(base64.b64encode(("import:" + PASSWORD).encode()).decode(), part)
            self.assertNotIn("env", kwargs, "the child gets the parent's environment, which never holds the password")
            self.assertEqual(kwargs["stdin"], __import__("subprocess").DEVNULL)
        for seen in self.run.seen:
            self.assertEqual(seen["auth_mode"], 0o600)
            self.assertEqual(seen["folder_mode"], 0o700)
            doc = json.loads(seen["auth_text"])
            token = doc["auths"][REGISTRY]["auth"]
            self.assertEqual(base64.b64decode(token).decode(), "import:" + PASSWORD)
        self.assertEqual(os.listdir(self.scratch), [], "the auth files are removed")
        for _, url, _ in self.nexus.requests:
            self.assertNotIn(PASSWORD, urllib.parse.unquote(url))

    def test_the_password_is_sent_only_as_a_basic_header_and_read_each_time(self):
        store = self.store()
        store.ping()
        with open(self.pw, "w", encoding="utf-8") as fh:
            fh.write("changed-pw\n")
        store.ping()
        first, last = self.nexus.requests[0], self.nexus.requests[-1]
        self.assertEqual(base64.b64decode(first[2]["Authorization"].split()[1]).decode(), "import:" + PASSWORD)
        self.assertEqual(base64.b64decode(last[2]["Authorization"].split()[1]).decode(), "import:changed-pw")

    def test_errors_do_not_hold_the_password(self):
        self.nexus.hang_up = True
        with self.assertRaises(store_mod.StoreError) as ctx:
            self.store().ping()
        self.assertNotIn(PASSWORD, str(ctx.exception))
        with self.assertRaises(ib.BundleError) as ctx:
            self.put(self.store(), "raw/b/x", b"1")
        self.assertNotIn(PASSWORD, str(ctx.exception))

    def test_a_missing_password_file_is_an_error(self):
        with self.assertRaises(store_mod.StoreError):
            self.store(password_file=os.path.join(self.dir, "nope")).ping()
        self.assertEqual(self.nexus.requests, [])


if __name__ == "__main__":
    unittest.main()
