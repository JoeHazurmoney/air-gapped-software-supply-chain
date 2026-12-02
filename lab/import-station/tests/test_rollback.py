"""Tests of the commit and the rollback (P1-F7-S2, #159): the alias is written in place, tags move only
after a good closure, and a failed run puts everything back, deleting only what this run added."""
import hashlib
import json
import os
import unittest
from unittest import mock

import fakes
import import_bundle as ib
import runhelp
from runhelp import NAME, OLD_ALIAS, RunCase


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    with open(path, "rb") as fh:
        return fh.read()


def journal_lines(path):
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh.read().splitlines()]


class WriteInPlaceTests(RunCase):
    def test_alias_written_in_place(self):
        before = os.stat(self.alias)
        ib.write_in_place(self.alias, "new text\n", self.prev)
        after = os.stat(self.alias)
        self.assertEqual((before.st_ino, before.st_dev), (after.st_ino, after.st_dev), "the inode stays")
        self.assertEqual(read(self.alias), b"new text\n")
        self.assertEqual(read(self.prev), OLD_ALIAS.encode())

    def test_a_shorter_text_leaves_no_old_tail(self):
        ib.write_in_place(self.alias, "x\n", self.prev)
        self.assertEqual(read(self.alias), b"x\n")

    def test_it_never_renames_replaces_or_deletes_and_makes_nothing_beside_the_alias(self):
        def refuse(*args, **kwargs):
            raise AssertionError("the alias must not be renamed, replaced or deleted")

        with mock.patch("os.rename", refuse), mock.patch("os.replace", refuse), \
                mock.patch("os.remove", refuse), mock.patch("os.unlink", refuse):
            ib.write_in_place(self.alias, "new\n", self.prev)
        self.assertEqual(os.listdir(self.alias_dir), ["alias.caddy"])

    def test_the_old_bytes_go_to_prev_in_the_state_folder(self):
        ib.write_in_place(self.alias, "new\n", self.prev)
        self.assertEqual(os.path.dirname(self.prev), self.state)
        ib.write_in_place(self.alias, "newer\n", self.prev)
        self.assertEqual(read(self.prev), b"new\n", "prev holds the bytes before the latest write")

    def test_a_missing_alias_is_not_made(self):
        os.remove(self.alias)
        with self.assertRaises(OSError):
            ib.write_in_place(self.alias, "new\n", self.prev)
        self.assertFalse(os.path.exists(self.alias))

    def test_the_text_is_synced(self):
        with mock.patch("os.fsync", wraps=os.fsync) as sync:
            ib.write_in_place(self.alias, "new\n", self.prev)
        self.assertGreaterEqual(sync.call_count, 2, "prev and the alias are both synced")

    def test_alias_restored_in_place(self):
        ib.write_in_place(self.alias, "new\n", self.prev)
        before = os.stat(self.alias)
        ib.restore_alias(self.alias, self.prev, OLD_ALIAS.encode())
        after = os.stat(self.alias)
        self.assertEqual(before.st_ino, after.st_ino)
        self.assertEqual(read(self.alias), OLD_ALIAS.encode())


class AliasTextTests(RunCase):
    def test_one_rewrite_per_repo(self):
        self.make()
        text = ib.alias_text(self.plan())
        rewrites = [ln for ln in text.splitlines() if not ln.startswith("#")]
        self.assertEqual(rewrites, ["uri replace /repository/raw-hosted/repos/current/test-rpm/ "
                                    "/repository/raw-hosted/repos/%s/test-rpm/" % NAME])
        self.assertTrue(text.endswith("\n"))
        self.assertIn(NAME, text.splitlines()[0])

    def test_a_folder_with_no_repodata_gets_no_rewrite(self):
        self.make()
        plan = self.plan()
        plan.sums["repos/other/Packages/x.rpm"] = "0" * 64
        self.assertEqual(ib.alias_text(plan).count("uri replace"), 1)


class CommitCase(RunCase):
    def load(self, **kwargs):
        self.make(**kwargs)
        return self.run_load()

    def run_load(self):
        self.the_plan = self.plan()
        self.journal = os.path.join(self.state, "runs", NAME + "-1.json")
        self.loaded = ib.load(self.the_plan, self.store, self.journal, sleep=lambda s: None)
        return self.loaded

    def commit(self):
        return ib.commit(self.the_plan, self.store, self.alias, self.prev, self.loaded, self.state,
                         sleep=lambda s: None)


class CommitTests(CommitCase):
    def test_tags_use_catalog_and_ref(self):
        self.load(images=runhelp.GITLAB_AND_ALMA)
        self.commit()
        docker = self.store.docker
        digests = {(i.catalog, i.ref): i.digest for i in self.the_plan.images}
        self.assertEqual(docker["gitlab-runner-image"]["v19.6.1"][1], digests[("gitlab-runner-image", "v19.6.1")])
        self.assertEqual(docker["almalinux-bootc-10.3"]["10.3-2026.01"][1],
                         digests[("almalinux-bootc-10.3", "10.3-2026.01")])
        self.assertEqual(docker["almalinux-bootc-10.3"]["stable"][1], digests[("almalinux-bootc-10.3", "10.3-2026.02")],
                         "stable follows the newest version")
        self.assertEqual(docker["gitlab-runner-image"]["stable"][1], digests[("gitlab-runner-image", "v19.6.1")])

    def test_the_staging_tags_are_deleted_by_component_id(self):
        self.load(images=runhelp.GITLAB_AND_ALMA)
        ids = {row["component_id"] for row in self.loaded["staged"]}
        self.commit()
        deleted = {w[1] for w in self.store.writes if w[0] == "delete_component"}
        self.assertEqual(deleted, ids)
        for tags in self.store.docker.values():
            self.assertEqual([t for t in tags if t.startswith("import-")], [])

    def test_commit_records_the_old_digests_and_moves_tags(self):
        self.load()
        old = "sha256:" + "ab" * 32
        self.seed_image("test-oci", "v1.0.0", old)
        result = self.commit()
        self.assertEqual(result["old_tags"]["test-oci:v1.0.0"], old)
        self.assertIsNone(result["old_tags"]["test-docker:v2.0.0"])
        new = {i.catalog: i.digest for i in self.the_plan.images}["test-oci"]
        self.assertEqual(self.store.docker["test-oci"]["v1.0.0"][1], new)
        moves = [l for l in journal_lines(self.journal) if l["op"] == "tag" and l["state"] == "intent"]
        self.assertIn({"op": "tag", "state": "intent", "repo": "test-oci", "tag": "v1.0.0", "digest": new, "old": old},
                      moves)

    def test_a_tag_already_on_the_digest_is_not_moved(self):
        self.load()
        same = {i.catalog: i.digest for i in self.the_plan.images}["test-oci"]
        self.seed_image("test-oci", "v1.0.0", same)
        self.seed_image("test-oci", "stable", same)
        self.commit()
        self.assertEqual([w for w in self.store.writes if w[0] == "tag" and w[1] == "test-oci"], [])

    def test_the_alias_state_and_check_files(self):
        self.load()
        result = self.commit()
        self.assertTrue(result["alias_changed"])
        self.assertEqual(read(self.alias).decode(), ib.alias_text(self.the_plan))
        self.assertEqual(read(self.prev), OLD_ALIAS.encode())
        repomd = read(os.path.join(self.bundle, "repos", "test-rpm", "repodata", "repomd.xml"))
        self.assertEqual(read(os.path.join(self.state, "alias-check.txt")).decode(),
                         "test-rpm %s\n" % sha(repomd))
        record = json.loads(read(os.path.join(self.state, "imported", NAME + ".json")))
        self.assertEqual(record["manifest_sha256"], self.the_plan.manifest_sha256)
        self.assertEqual(record["bundle"], NAME)
        self.assertEqual(record["counts"], self.the_plan.counts)

    def test_the_imported_record_makes_verify_say_already_imported(self):
        self.load()
        self.commit()
        self.assertTrue(self.plan().already_imported)

    def test_an_unchanged_alias_is_not_reported_as_changed(self):
        self.load()
        with open(self.alias, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(ib.alias_text(self.the_plan))
        self.assertFalse(self.commit()["alias_changed"])

    def test_the_commit_is_journaled_before_each_change(self):
        self.load(images=runhelp.GITLAB_AND_ALMA)
        seen = []

        def hook(what):
            if what[0] == "tag":
                seen.append([l for l in journal_lines(self.journal) if l["op"] == "tag" and l["tag"] == what[2]
                             and l["repo"] == what[1]])

        self.store.on_write = hook
        self.commit()
        self.assertTrue(seen)
        for lines in seen:
            self.assertEqual([l["state"] for l in lines], ["intent"], "the intent is there before the write")
        done = [l for l in journal_lines(self.journal) if l["op"] == "tag" and l["state"] == "done"]
        self.assertTrue(all(l["component_id"] for l in done))
        alias = [l for l in journal_lines(self.journal) if l["op"] == "alias"]
        self.assertEqual([l["state"] for l in alias], ["intent"])

    def test_a_failing_tag_is_commit_failed(self):
        self.load()

        def hook(what):
            if what[0] == "tag":
                raise OSError("the registry said no")

        self.store.on_write = hook
        with self.assertRaises(ib.BundleError) as ctx:
            self.commit()
        self.assertEqual(ctx.exception.code, "COMMIT_FAILED")
        self.assertEqual(read(self.alias), OLD_ALIAS.encode(), "the alias is untouched when a tag fails")

    def test_a_tag_that_never_shows_is_commit_failed_after_a_bounded_wait(self):
        self.load()
        sleeps = []
        real = self.store.tag_image

        def tag_image(repo, digest, tag):
            real(repo, digest, tag)
            self.store.docker[repo].pop(tag)  # the search never shows it

        self.store.tag_image = tag_image
        with self.assertRaises(ib.BundleError) as ctx:
            ib.commit(self.the_plan, self.store, self.alias, self.prev, self.loaded, self.state, sleep=sleeps.append)
        self.assertEqual(ctx.exception.code, "COMMIT_FAILED")
        self.assertEqual(len(sleeps), ib.LAG_TRIES - 1)

    def test_a_failure_writing_the_state_is_commit_failed(self):
        self.load()
        with open(os.path.join(self.state, "imported"), "w") as fh:  # a file where the folder should be
            fh.write("x")
        with self.assertRaises(ib.BundleError) as ctx:
            self.commit()
        self.assertEqual(ctx.exception.code, "COMMIT_FAILED")

    def test_a_missing_alias_file_is_commit_failed(self):
        self.load()
        os.remove(self.alias)
        with self.assertRaises(ib.BundleError) as ctx:
            self.commit()
        self.assertEqual(ctx.exception.code, "COMMIT_FAILED")
        self.assertFalse(os.path.exists(self.alias))

    def test_a_ref_called_stable_that_is_not_the_newest_is_commit_failed(self):
        self.load(images=[{"catalog": "c", "ref": "stable", "version": "v1", "form": "oci"},
                          {"catalog": "c", "ref": "v2", "version": "v2", "form": "oci"}])
        with self.assertRaises(ib.BundleError) as ctx:
            self.commit()
        self.assertEqual(ctx.exception.code, "COMMIT_FAILED")


class RollbackTests(CommitCase):
    def before(self):
        return ib.snapshot(self.store, self.alias)

    def rollback(self, before, problems=None):
        return ib.rollback(self.journal, self.store, self.alias, self.prev, before, problems=problems,
                           sleep=lambda s: None)

    def deletes(self):
        return [w for w in self.store.writes if w[0].startswith("delete")]

    # --- a load that stopped part way ----------------------------------------------------------------------

    def test_a_load_is_rolled_back(self):
        self.make(images=runhelp.GITLAB_AND_ALMA)
        before = self.before()
        self.journal = os.path.join(self.state, "runs", "j.json")
        ib.load(self.plan(), self.store, self.journal, sleep=lambda s: None)
        self.assertNotEqual(self.before(), before)
        problems = []
        self.assertTrue(self.rollback(before, problems), problems)
        self.assertEqual(self.before(), before)
        self.assertEqual(problems, [])

    def test_rollback_deletes_by_id(self):
        self.load(images=runhelp.GITLAB_AND_ALMA)
        asset_ids = set(self.loaded["raw"].values())
        component_ids = {row["component_id"] for row in self.loaded["staged"]}
        before = ib.snapshot(fakes.FakeStore(), self.alias)
        self.store.writes.clear()
        self.assertTrue(self.rollback(before))
        kinds = {w[0] for w in self.store.writes}
        self.assertEqual(kinds, {"delete_asset", "delete_component"}, "nothing else is written")
        self.assertEqual({w[1] for w in self.store.writes if w[0] == "delete_asset"}, asset_ids)
        self.assertEqual({w[1] for w in self.store.writes if w[0] == "delete_component"}, component_ids)
        self.assertEqual(len(self.store.writes), len(asset_ids) + len(component_ids), "each id once")

    def test_rollback_keeps_shared_digest(self):
        self.make()
        first = self.plan()
        j1 = os.path.join(self.state, "runs", "one.json")
        loaded = ib.load(first, self.store, j1, sleep=lambda s: None)
        ib.commit(first, self.store, self.alias, self.prev, loaded, self.state, sleep=lambda s: None)
        digest = self.store.docker["test-oci"]["v1.0.0"][1]
        # Bundle 2 holds the same image under the same ref, so it stages digest D again and then fails.
        self.make(name="target-a-2000.01-2")
        before = self.before()
        second = ib.verify(self.bundle, self.store, self.state, self.scratch)
        self.journal = os.path.join(self.state, "runs", "two.json")
        ib.load(second, self.store, self.journal, sleep=lambda s: None)
        self.assertIn("import-target-a-2000.01-2-1", self.store.docker["test-oci"])
        self.assertEqual(self.store.docker["test-oci"]["import-target-a-2000.01-2-1"][1], digest)
        self.assertTrue(self.rollback(before))
        self.assertEqual(self.store.docker["test-oci"]["v1.0.0"][1], digest, "v1 still points at D")
        self.assertNotIn("import-target-a-2000.01-2-1", self.store.docker["test-oci"])
        self.assertEqual(self.before(), before)

    def test_rollback_incomplete_is_loud(self):
        self.load()
        before = ib.snapshot(fakes.FakeStore(), self.alias)
        victim = sorted(self.loaded["raw"].values())[2]

        def hook(what):
            if what == ("delete_asset", victim):
                raise OSError("the store refused the delete")

        self.store.on_write = hook
        problems = []
        self.assertFalse(self.rollback(before, problems))
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(any(victim in p for p in problems), problems)
        self.assertTrue(any("differs" in p or "left" in p for p in problems), problems)
        self.assertEqual(len(self.store.raw), 1, "the others were still deleted")

    def test_a_difference_the_journal_does_not_explain_is_incomplete(self):
        before = self.before()
        self.load()
        self.store.raw["raw/elsewhere"] = ("stray", "f" * 64)  # nothing in the journal made it
        problems = []
        self.assertFalse(self.rollback(before, problems))
        self.assertTrue(any("raw/elsewhere" in p for p in problems), problems)

    def test_a_missing_journal_is_empty_and_the_snapshot_decides(self):
        gone = os.path.join(self.state, "no-such.json")
        before = self.before()
        self.assertTrue(ib.rollback(gone, self.store, self.alias, self.prev, before, sleep=lambda s: None))
        self.store.raw["raw/left-behind"] = ("asset-x", "f" * 64)
        problems = []
        self.assertFalse(ib.rollback(gone, self.store, self.alias, self.prev, before, problems=problems,
                                     sleep=lambda s: None))
        self.assertTrue(any("raw/left-behind" in p for p in problems), problems)

    # --- the pre-existing asset rules (it must never delete what this run did not add) -----------------------

    def raw_journal(self, *lines):
        self.journal = os.path.join(self.state, "runs", "hand.json")
        os.makedirs(os.path.dirname(self.journal), exist_ok=True)
        with open(self.journal, "w", encoding="utf-8") as fh:
            for line in lines:
                fh.write(json.dumps(line) + "\n")

    def test_an_intent_with_no_end_deletes_what_has_the_bundles_hash(self):
        place, data = "repos/%s/x/a.rpm" % NAME, b"the bundle's bytes"
        self.raw_journal({"op": "raw", "state": "intent", "path": place, "bundle_path": "repos/x/a.rpm",
                          "sha256": sha(data)})
        self.store.raw[place] = ("found-1", sha(data))  # the write happened, but its answer was lost
        before = {"raw": {}, "docker": {}, "alias": read(self.alias)}
        self.assertTrue(self.rollback(before))
        self.assertEqual(self.deletes(), [("delete_asset", "found-1")])
        self.assertEqual(self.store.raw, {})

    def test_an_intent_with_no_end_waits_for_a_search_that_lags(self):
        place, data = "repos/%s/x/a.rpm" % NAME, b"the bundle's bytes"
        self.raw_journal({"op": "raw", "state": "intent", "path": place, "bundle_path": "repos/x/a.rpm",
                          "sha256": sha(data)})
        self.store.raw[place] = ("found-1", sha(data))
        real, hidden, waits = self.store.list_raw, [2], []

        def list_raw(prefix):  # the search does not show the new asset for the first two looks
            if hidden[0] > 0 and prefix == place:
                hidden[0] -= 1
                return {}
            return real(prefix)

        self.store.list_raw = list_raw
        before = {"raw": {}, "docker": {}, "alias": read(self.alias)}
        self.assertTrue(ib.rollback(self.journal, self.store, self.alias, self.prev, before, sleep=waits.append))
        self.assertEqual(self.deletes(), [("delete_asset", "found-1")])
        self.assertEqual(len(waits), 2)

    def test_an_intent_with_no_end_leaves_an_asset_with_another_hash(self):
        place = "repos/%s/x/a.rpm" % NAME
        self.raw_journal({"op": "raw", "state": "intent", "path": place, "bundle_path": "repos/x/a.rpm",
                          "sha256": sha(b"the bundle's bytes")})
        self.store.raw[place] = ("theirs-1", sha(b"somebody else's bytes"))
        before = {"raw": {place: sha(b"somebody else's bytes")}, "docker": {}, "alias": read(self.alias)}
        problems = []
        self.assertFalse(self.rollback(before, problems), "left in place, so the rollback says it is incomplete")
        self.assertEqual(self.deletes(), [])
        self.assertIn(place, self.store.raw)
        self.assertEqual(len(problems), 1)
        self.assertIn(place, problems[0])

    def test_an_intent_with_no_end_and_no_hash_in_the_journal_deletes_nothing(self):
        place = "repos/%s/x/a.rpm" % NAME
        self.raw_journal({"op": "raw", "state": "intent", "path": place, "bundle_path": "repos/x/a.rpm"})
        self.store.raw[place] = ("theirs-1", "a" * 64)
        before = {"raw": {place: "a" * 64}, "docker": {}, "alias": read(self.alias)}
        self.assertFalse(self.rollback(before))
        self.assertEqual(self.deletes(), [])

    def test_a_refused_write_is_never_deleted(self):
        place = "repos/%s/x/a.rpm" % NAME
        data = b"identical bytes already there"
        self.raw_journal({"op": "raw", "state": "intent", "path": place, "bundle_path": "repos/x/a.rpm",
                          "sha256": sha(data)},
                         {"op": "raw", "state": "refused", "path": place})
        self.store.raw[place] = ("theirs-1", sha(data))  # same bytes, and still not ours
        before = {"raw": {place: sha(data)}, "docker": {}, "alias": read(self.alias)}
        self.assertTrue(self.rollback(before))
        self.assertEqual(self.deletes(), [])
        self.assertIn(place, self.store.raw)

    def test_an_intent_with_no_end_for_an_item_that_never_arrived_is_fine(self):
        place = "repos/%s/x/a.rpm" % NAME
        self.raw_journal({"op": "raw", "state": "intent", "path": place, "bundle_path": "repos/x/a.rpm",
                          "sha256": "a" * 64})
        before = {"raw": {}, "docker": {}, "alias": read(self.alias)}
        self.assertTrue(self.rollback(before))
        self.assertEqual(self.deletes(), [])

    def test_a_staging_tag_with_no_end_is_deleted_only_when_the_digest_matches(self):
        digest = "sha256:" + "11" * 32
        stage = "import-%s-1" % NAME
        line = {"op": "image", "state": "intent", "repo": "test-oci", "tag": stage, "digest": digest}
        before = {"raw": {}, "docker": {}, "alias": read(self.alias)}
        self.raw_journal(line)
        self.store.docker = {"test-oci": {stage: ("comp-1", digest)}}
        self.assertTrue(self.rollback(before), "the digest is the lock's, so it is ours")
        self.assertEqual(self.deletes(), [("delete_component", "comp-1")])
        self.store.writes.clear()
        other = "sha256:" + "22" * 32
        self.store.docker = {"test-oci": {stage: ("comp-9", other)}}
        before = {"raw": {}, "docker": {"test-oci": {stage: other}}, "alias": read(self.alias)}
        problems = []
        self.assertFalse(self.rollback(before, problems))
        self.assertEqual(self.deletes(), [])
        self.assertIn("test-oci:" + stage, problems[0])

    # --- moved tags ------------------------------------------------------------------------------------------

    def test_moved_tags_go_back_and_new_tags_go_away(self):
        self.make()
        old = "sha256:" + "ab" * 32
        self.seed_image("test-oci", "v1.0.0", old)
        self.seed_image("test-oci", "stable", old)
        before = self.before()
        self.run_load()
        self.commit()
        self.assertNotEqual(self.store.docker["test-oci"]["v1.0.0"][1], old)
        self.assertIn("v2.0.0", self.store.docker["test-docker"])
        self.assertTrue(self.rollback(before))
        self.assertEqual(self.store.docker["test-oci"]["v1.0.0"][1], old)
        self.assertEqual(self.store.docker["test-oci"]["stable"][1], old)
        self.assertNotIn("v2.0.0", self.store.docker.get("test-docker", {}))
        self.assertEqual(self.before(), before)
        self.assertEqual(read(self.alias), OLD_ALIAS.encode())

    def test_the_alias_goes_back_in_place(self):
        self.load()
        before = ib.snapshot(fakes.FakeStore(), self.alias)
        self.commit()
        inode = os.stat(self.alias).st_ino
        self.assertNotEqual(read(self.alias), OLD_ALIAS.encode())
        self.assertTrue(self.rollback(before))
        self.assertEqual(read(self.alias), OLD_ALIAS.encode())
        self.assertEqual(os.stat(self.alias).st_ino, inode)

    def test_a_stale_prev_file_is_not_put_back(self):
        """.prev is from an older import. If this run never touched the alias, it must not be restored."""
        self.load()
        before = ib.snapshot(fakes.FakeStore(), self.alias)
        with open(self.prev, "wb") as fh:
            fh.write(b"# from an older import\n")
        self.assertTrue(self.rollback(before))
        self.assertEqual(read(self.alias), OLD_ALIAS.encode())

    def test_a_stale_prev_file_does_not_beat_the_snapshot_when_the_alias_was_touched(self):
        self.load()
        before = ib.snapshot(fakes.FakeStore(), self.alias)
        ib.commit(self.the_plan, self.store, self.alias, self.prev, self.loaded, self.state, sleep=lambda s: None)
        with open(self.prev, "wb") as fh:  # prev was damaged
            fh.write(b"# damaged\n")
        self.assertTrue(self.rollback(before))
        self.assertEqual(read(self.alias), OLD_ALIAS.encode())


if __name__ == "__main__":
    unittest.main()
