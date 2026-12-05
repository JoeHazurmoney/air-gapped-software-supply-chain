"""Tests for bin/check_lock.py (story P1-F1-S8).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

Most tests build the index in memory with the helpers of test_resolve, resolve the manifest
the way the bot does, and then spoil the lock in one way. The ocp and command-line tests load
the P1-F5-S2 fixture through git, as test_approved_index does.
"""
import contextlib
import copy
import dataclasses
import io
import os
import sys
import unittest
from unittest import mock

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import check_lock  # noqa: E402
import lockfile  # noqa: E402
import resolve  # noqa: E402
import test_approved_index as tai  # noqa: E402
import test_resolve as tr  # noqa: E402

META_COMMIT = "9a" * 20


def codes(findings):
    return [f.code for f in findings]


class LockCase(unittest.TestCase):
    """Target A in small: two pinned RPMs and a raw file, an AppStream channel and a pinned image."""

    def setUp(self):
        self.manifest = {"system": "target-a", "entries": [
            tr.pinned(tr.RUNNER, "19.6.1"), tr.pinned(tr.ANSIBLE, "14.0.1"),
            tr.channel(tr.APPSTREAM, arch="x86_64"), tr.pinned(tr.IMAGE, "v19.6.1")]}
        self.image = tr.image_item(tr.IMAGE, tr.IMAGE, "linux/amd64", tr.IMAGE_INDEX)
        self.items = (tr.rpm_items(tr.RUNNER, tr.packages(tr.RUNNER))
                      + tr.rpm_items(tr.APPSTREAM, tr.packages(tr.APPSTREAM))
                      + [tr.file_item(tr.ANSIBLE, tr.ANSIBLE_FILE, sha=tr.ANSIBLE_SHA), self.image])
        self.index = tr.index_of(*self.items)
        self.main = None

    def manifest_bytes(self, manifest=None):
        return yaml.safe_dump(manifest or self.manifest, sort_keys=False).encode()

    def bot_lock(self, manifest=None, catalog=None, index=None, main=None):
        """The lock the bot would write for this manifest."""
        manifest = manifest or self.manifest
        meta = {"manifest_sha256": lockfile.manifest_sha256(self.manifest_bytes(manifest)),
                "catalog_commit": META_COMMIT}
        res = resolve.resolve(manifest, catalog or tr.CATALOG, index or self.index, main, meta)
        self.assertEqual(res.errors, {})
        return res.lock

    def run_check(self, lock, manifest=None, catalog=None, index=None, main=None, mode="mr"):
        text = None if lock is None else lockfile.dump(lock)
        return check_lock.check(self.manifest_bytes(manifest), text, catalog or tr.CATALOG,
                                index or self.index, main, mode)

    def entry(self, lock, cid):
        return next(e for e in lock["entries"] if e["catalog"] == cid)


class PassTests(LockCase):
    def test_bot_lock_passes(self):
        lock = self.bot_lock()
        self.assertEqual(self.run_check(lock, mode="mr"), [])
        self.assertEqual(self.run_check(lock, mode="build"), [])
        # With main's copy of the same lock, nothing changes.
        self.assertEqual(self.run_check(lock, main=copy.deepcopy(lock)), [])

    def test_only_codes_of_the_closed_list_exist(self):
        self.assertEqual(len(set(check_lock.CODES)), 12)
        self.assertEqual(set(check_lock.CODES), {
            "NO_LOCK", "LOCK_STALE", "PIN_MISMATCH", "NOT_APPROVED", "NOT_RESOLVED", "NO_APPROVED_CONTENT",
            "CHANNEL_MISMATCH", "UNKNOWN_CHANNEL_KEY", "UNSUPPORTED_ENTRY", "STORE_MISMATCH", "AMBIGUOUS",
            "BAD_INDEX"})


class FileAndImageTests(LockCase):
    def test_hand_edited_hash_fails(self):
        lock = self.bot_lock()
        self.entry(lock, tr.RUNNER)["files"][0]["sha256"] = "ab" * 32
        for mode in ("mr", "build"):
            found = self.run_check(lock, mode=mode)
            self.assertEqual(codes(found), ["NOT_APPROVED"], found)
            self.assertEqual(found[0].entry, tr.RUNNER)
            self.assertIn("not in the approved index", found[0].message)

    def test_a_hash_that_is_not_hex_fails(self):
        lock = self.bot_lock()
        self.entry(lock, tr.RUNNER)["files"][0]["sha256"] = "nonsense"
        self.assertEqual(codes(self.run_check(lock)), ["NOT_APPROVED"])

    def test_size_differs_from_index_fails(self):
        lock = self.bot_lock()
        row = self.entry(lock, tr.ANSIBLE)["files"][0]
        want = self.index.by_sha256(tr.ANSIBLE_SHA).size
        row["size"] = want + 1
        found = self.run_check(lock)
        self.assertEqual(codes(found), ["NOT_APPROVED"])
        self.assertIn(str(want + 1), found[0].message)
        self.assertIn(str(want), found[0].message)

    def test_null_catalog_match_fails(self):
        item = dataclasses.replace(self.index.by_sha256(tr.ANSIBLE_SHA), catalog_entry=None, catalog_value=None)
        index = tr.index_of(*[item if i.sha256 == item.sha256 else i for i in self.items])
        found = self.run_check(self.bot_lock(), index=index)
        self.assertEqual(codes(found), ["NOT_APPROVED"])
        self.assertEqual(found[0].entry, tr.ANSIBLE)
        self.assertIn("no catalog match", found[0].message)

    def test_record_for_other_catalog_entry_fails(self):
        item = dataclasses.replace(self.index.by_sha256(tr.ANSIBLE_SHA), catalog_entry="some-other-entry")
        index = tr.index_of(*[item if i.sha256 == item.sha256 else i for i in self.items])
        found = self.run_check(self.bot_lock(), index=index, mode="build")
        self.assertEqual(codes(found), ["NOT_APPROVED"])
        self.assertIn("some-other-entry", found[0].message)
        self.assertIn(tr.ANSIBLE, found[0].message)

    def test_a_file_missing_from_the_index_fails_in_every_entry_kind(self):
        gone = [i for i in self.items if i.sha256 not in (self.image.sha256, tr.ANSIBLE_SHA)]
        found = self.run_check(self.bot_lock(), index=tr.index_of(*gone), mode="build")
        self.assertEqual(sorted((f.code, f.entry) for f in found),
                         [("NOT_APPROVED", tr.ANSIBLE), ("NOT_APPROVED", tr.IMAGE)])

    def test_store_place_must_match_the_index(self):
        lock = self.bot_lock()
        self.entry(lock, tr.ANSIBLE)["files"][0]["store"]["path"] = "sha256/other/evil.tar.gz"
        found = self.run_check(lock)
        self.assertEqual(codes(found), ["NOT_APPROVED"])
        self.assertIn("stored at", found[0].message)

    def test_drop_and_record_must_match_the_index(self):
        lock = self.bot_lock()
        row = self.entry(lock, tr.RUNNER)["files"][0]
        row["drop"], row["record"] = "drop-9", "records/elsewhere.json"
        self.assertEqual(codes(self.run_check(lock)), ["NOT_APPROVED", "NOT_APPROVED"])

    def test_a_metadata_row_is_checked_too(self):
        meta = tr.file_item(tr.APPSTREAM, "aaaa-updateinfo.xml.gz")
        index = tr.index_of(*self.items, meta)
        lock = self.bot_lock(index=index)
        row = self.entry(lock, tr.APPSTREAM)["metadata"][0]
        self.assertEqual(self.run_check(lock, index=index), [])
        row["size"] = 1
        found = self.run_check(lock, index=index)
        self.assertEqual(codes(found), ["NOT_APPROVED"])
        self.assertIn("metadata file aaaa-updateinfo.xml.gz", found[0].message)

    def test_image_digest_size_platform_and_store_are_checked(self):
        lock = self.bot_lock()
        row = self.entry(lock, tr.IMAGE)["images"][0]
        self.assertEqual(self.run_check(lock), [])
        spoiled = {"digest": "sha256:" + "ab" * 32, "size": 5, "platform": "linux/arm64"}
        for key, value in spoiled.items():
            changed = copy.deepcopy(lock)
            self.entry(changed, tr.IMAGE)["images"][0][key] = value
            found = self.run_check(changed)
            self.assertTrue(found and set(codes(found)) == {"NOT_APPROVED"}, (key, found))
        changed = copy.deepcopy(lock)
        self.entry(changed, tr.IMAGE)["images"][0]["store"]["tag"] = "0" * 16
        found = self.run_check(changed)
        self.assertEqual(codes(found), ["NOT_APPROVED"])
        self.assertEqual(row["store"]["tag"], self.image.sha256[:16])

    def test_a_file_hash_is_not_an_image(self):
        lock = self.bot_lock()
        self.entry(lock, tr.IMAGE)["images"][0]["digest"] = "sha256:" + tr.ANSIBLE_SHA
        found = self.run_check(lock)
        self.assertIn("NOT_APPROVED", codes(found))
        self.assertIn("of kind file", found[0].message)

    def test_gpg_key_must_be_the_one_the_packages_carry(self):
        lock = self.bot_lock()
        self.entry(lock, tr.RUNNER)["gpg_key"]["sha256"] = "cd" * 32
        found = self.run_check(lock)
        self.assertEqual(codes(found), ["NOT_APPROVED"])
        self.assertIn("gpg_key", found[0].message)
        lock = self.bot_lock()
        del self.entry(lock, tr.RUNNER)["gpg_key"]
        self.assertEqual(codes(self.run_check(lock)), ["NOT_APPROVED"])

    def test_an_entry_that_locks_nothing_fails(self):
        lock = self.bot_lock()
        del self.entry(lock, tr.ANSIBLE)["files"]
        self.assertEqual(codes(self.run_check(lock, mode="build")), ["LOCK_STALE"])

    def test_a_malformed_row_list_is_stale_not_a_crash(self):
        lock = self.bot_lock()
        self.entry(lock, tr.ANSIBLE)["files"] = ["not a mapping"]
        found = check_lock.check(self.manifest_bytes(), yaml.safe_dump(lock), tr.CATALOG, self.index, None, "build")
        self.assertEqual(codes(found), ["LOCK_STALE"])


class ManifestAndPinTests(LockCase):
    def test_pin_without_lock_change_fails(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["entries"][0]["pinned"] = "19.7.0"
        lock = self.bot_lock()
        # The hash is right, so only the pin is wrong.
        lock["manifest_sha256"] = lockfile.manifest_sha256(self.manifest_bytes(manifest))
        found = self.run_check(lock, manifest=manifest)
        self.assertEqual(codes(found), ["PIN_MISMATCH"], found)
        self.assertEqual(found[0].entry, tr.RUNNER)
        self.assertIn("19.7.0", found[0].message)
        self.assertIn("19.6.1", found[0].message)

    def test_manifest_changed_lock_not(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["description"] = "now with a description"
        for mode in ("mr", "build"):
            found = self.run_check(self.bot_lock(), manifest=manifest, mode=mode)
            self.assertEqual(codes(found), ["LOCK_STALE"], found)
            self.assertIsNone(found[0].entry)

    def test_a_pin_turned_into_a_channel_is_a_mismatch(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["entries"][1] = tr.channel(tr.ANSIBLE, arch="x86_64")
        lock = self.bot_lock()
        lock["manifest_sha256"] = lockfile.manifest_sha256(self.manifest_bytes(manifest))
        self.assertEqual(codes(self.run_check(lock, manifest=manifest, mode="build")), ["LOCK_STALE"])
        # And a channel entry turned into a pin.
        manifest = copy.deepcopy(self.manifest)
        manifest["entries"][2] = tr.pinned(tr.APPSTREAM, "1.0")
        lock = self.bot_lock()
        lock["manifest_sha256"] = lockfile.manifest_sha256(self.manifest_bytes(manifest))
        found = self.run_check(lock, manifest=manifest, mode="build")
        self.assertEqual(codes(found), ["PIN_MISMATCH"])
        self.assertIn("not a pin", found[0].message)

    def test_entries_missing_or_extra_are_stale(self):
        lock = self.bot_lock()
        manifest = copy.deepcopy(self.manifest)
        manifest["entries"].append(tr.pinned("new-entry", "1.0"))
        lock["manifest_sha256"] = lockfile.manifest_sha256(self.manifest_bytes(manifest))
        found = self.run_check(lock, manifest=manifest, mode="build")
        self.assertEqual([(f.code, f.entry) for f in found], [("LOCK_STALE", "new-entry")])
        manifest = copy.deepcopy(self.manifest)
        del manifest["entries"][1]
        lock["manifest_sha256"] = lockfile.manifest_sha256(self.manifest_bytes(manifest))
        found = self.run_check(lock, manifest=manifest, mode="build")
        self.assertEqual([(f.code, f.entry) for f in found], [("LOCK_STALE", tr.ANSIBLE)])

    def test_lock_for_another_system_is_stale(self):
        lock = self.bot_lock()
        lock["system"] = "target-b"
        found = self.run_check(lock, mode="build")
        self.assertEqual(codes(found), ["LOCK_STALE"])
        self.assertIn("target-b", found[0].message)

    def test_a_duplicate_manifest_entry_fails(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["entries"].append(tr.pinned(tr.RUNNER, "19.6.1"))
        lock = self.bot_lock()
        lock["manifest_sha256"] = lockfile.manifest_sha256(self.manifest_bytes(manifest))
        found = self.run_check(lock, manifest=manifest, mode="build")
        self.assertEqual([(f.code, f.entry) for f in found], [("NOT_RESOLVED", tr.RUNNER)])

    def test_unreadable_manifest_and_lock(self):
        lock = lockfile.dump(self.bot_lock())
        found = check_lock.check(b"entries: [unclosed", lock, tr.CATALOG, self.index, None, "mr")
        self.assertEqual(codes(found), ["NOT_RESOLVED"])
        found = check_lock.check(self.manifest_bytes(), "entries: [unclosed", tr.CATALOG, self.index, None, "mr")
        self.assertEqual(codes(found), ["LOCK_STALE"])
        found = check_lock.check(self.manifest_bytes(), "schema_version: 2\n", tr.CATALOG, self.index, None, "mr")
        self.assertEqual(codes(found), ["LOCK_STALE"])

    def test_bad_mode_is_refused(self):
        with self.assertRaises(ValueError):
            check_lock.check(self.manifest_bytes(), None, tr.CATALOG, self.index, None, "later")


class MissingLockTests(LockCase):
    def test_first_lock_missing_passes_only_when_main_has_none(self):
        self.assertEqual(self.run_check(None, main=None, mode="mr"), [])
        found = self.run_check(None, main=self.bot_lock(), mode="mr")
        self.assertEqual(codes(found), ["NO_LOCK"])
        # An empty file is a missing lock.
        for blank in ("", "  \n"):
            found = check_lock.check(self.manifest_bytes(), blank, tr.CATALOG, self.index, self.bot_lock(), "mr")
            self.assertEqual(codes(found), ["NO_LOCK"])
            self.assertEqual(check_lock.check(self.manifest_bytes(), blank, tr.CATALOG, self.index, None, "mr"), [])

    def test_the_build_always_needs_a_lock(self):
        self.assertEqual(codes(self.run_check(None, main=None, mode="build")), ["NO_LOCK"])


class FreshnessTests(LockCase):
    def newer_nginx_catalog(self):
        entry = copy.deepcopy(tr.CATALOG[tr.APPSTREAM])
        entry["source"]["packages"].append("nginx-2:1.26.3-16.el10_3.4.alma.1.x86_64")
        return tr.catalog_with(almalinux_10_appstream=entry)

    def test_held_entry_equal_to_main_passes(self):
        main = self.bot_lock()
        catalog = self.newer_nginx_catalog()  # one new package, not in the index: AppStream waits
        meta = {"manifest_sha256": lockfile.manifest_sha256(self.manifest_bytes()), "catalog_commit": META_COMMIT}
        res = resolve.resolve(self.manifest, catalog, self.index, main, meta)
        self.assertEqual((res.errors, res.held), ({}, [tr.APPSTREAM]))
        held = self.entry(res.lock, tr.APPSTREAM)
        self.assertEqual(held["state"], "held")
        for mode in ("mr", "build"):
            self.assertEqual(self.run_check(res.lock, catalog=catalog, main=main, mode=mode), [])
        # The lock may list other waiting content. Only `state` and `waiting` may differ from main.
        held["waiting"] = ["something else"]
        self.assertEqual(self.run_check(res.lock, catalog=catalog, main=main), [])

    def test_held_entry_that_differs_from_main_fails(self):
        main = self.bot_lock()
        catalog = self.newer_nginx_catalog()
        meta = {"manifest_sha256": lockfile.manifest_sha256(self.manifest_bytes()), "catalog_commit": META_COMMIT}
        lock = resolve.resolve(self.manifest, catalog, self.index, main, meta).lock
        # Take one approved file out of the held entry. Every remaining row is still approved.
        del self.entry(lock, tr.APPSTREAM)["files"][0]
        found = self.run_check(lock, catalog=catalog, main=main)
        self.assertEqual([(f.code, f.entry) for f in found], [("NOT_RESOLVED", tr.APPSTREAM)])
        self.assertIn("files", found[0].message)
        # With no entry on main at all, there is nothing to hold. The resolver says so.
        found = self.run_check(lock, catalog=catalog, main=None)
        self.assertEqual([(f.code, f.entry) for f in found], [("NO_APPROVED_CONTENT", tr.APPSTREAM)])

    def test_held_entry_that_could_move_is_stale(self):
        main = self.bot_lock()
        held = copy.deepcopy(main)
        entry = self.entry(held, tr.APPSTREAM)
        entry["state"], entry["waiting"] = "held", ["nginx"]
        found = self.run_check(held, main=main)
        self.assertEqual([(f.code, f.entry) for f in found], [("NOT_RESOLVED", tr.APPSTREAM)])
        self.assertIn("approved now", found[0].message)

    def test_stale_entry_not_held_fails(self):
        old_catalog = tr.catalog_with(almalinux_10_appstream=tr.appstream_without(
            tr.NGINX_NEW, "nginx-filesystem-2:1.26.3-16.el10_3.3.alma.1.noarch"))
        old = self.bot_lock(catalog=old_catalog)
        # The new nginx builds are approved by now, and the catalog carries them.
        found = self.run_check(old, main=old)
        self.assertEqual([(f.code, f.entry) for f in found], [("NOT_RESOLVED", tr.APPSTREAM)])
        self.assertIn("stale", found[0].message)
        self.assertEqual(codes(self.run_check(old, main=None)), ["NOT_RESOLVED"])

    def test_a_current_entry_with_unapproved_content_must_be_held(self):
        main = self.bot_lock()
        found = self.run_check(main, catalog=self.newer_nginx_catalog(), main=main)
        self.assertEqual([(f.code, f.entry) for f in found], [("NOT_RESOLVED", tr.APPSTREAM)])
        self.assertIn("held", found[0].message)

    def test_build_mode_skips_freshness(self):
        old_catalog = tr.catalog_with(almalinux_10_appstream=tr.appstream_without(
            tr.NGINX_NEW, "nginx-filesystem-2:1.26.3-16.el10_3.3.alma.1.noarch"))
        old = self.bot_lock(catalog=old_catalog)
        self.assertEqual(codes(self.run_check(old, mode="mr")), ["NOT_RESOLVED"])
        self.assertEqual(self.run_check(old, mode="build"), [])

    def test_a_resolver_error_is_never_a_pass(self):
        lock = self.bot_lock()
        catalog = {k: v for k, v in tr.CATALOG.items() if k != tr.RUNNER}
        found = self.run_check(lock, catalog=catalog)
        self.assertEqual([(f.code, f.entry) for f in found], [("NOT_RESOLVED", tr.RUNNER)])
        self.assertIn("not fresh", found[0].message)
        # The build does not resolve, so it does not see this.
        self.assertEqual(self.run_check(lock, catalog=catalog, mode="build"), [])

    def test_resolver_codes_come_through(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["entries"][2] = tr.channel(tr.APPSTREAM, arch="x86_64", colour="red")
        lock = self.bot_lock()
        lock["manifest_sha256"] = lockfile.manifest_sha256(self.manifest_bytes(manifest))
        self.entry(lock, tr.APPSTREAM)["channel"] = {"arch": "x86_64", "colour": "red"}
        found = self.run_check(lock, manifest=manifest)
        self.assertEqual([(f.code, f.entry) for f in found], [("UNKNOWN_CHANNEL_KEY", tr.APPSTREAM)])

    def test_one_mistake_gives_one_finding(self):
        lock = self.bot_lock()
        self.entry(lock, tr.RUNNER)["files"][0]["sha256"] = "ab" * 32
        self.assertEqual(codes(self.run_check(lock)), ["NOT_APPROVED"])


class OcpAndCliTests(tai.IndexCase):
    """The ocp block and the command line, against the P1-F5-S2 fixture."""
    CID = "openshift-mirror"

    def setUp(self):
        super().setUp()
        entry = copy.deepcopy(tr.CATALOG[tr.OCP])
        entry["id"] = self.CID
        entry["source"]["operators"]["packages"] = [
            {"name": "web-terminal", "channel": "fast", "version": "v1.11.0"},
            {"name": "3scale-operator", "channel": "threescale-2.15", "version": "0.12.1"}]
        self.catalog = {self.CID: entry}
        self.manifest = {"system": "target-a", "entries": [tr.pinned(self.CID, tr.OCP_INDEX)]}
        self.index = self.load()
        self.text = yaml.safe_dump(self.manifest, sort_keys=False).encode()
        meta = {"manifest_sha256": lockfile.manifest_sha256(self.text), "catalog_commit": META_COMMIT}
        res = resolve.resolve(self.manifest, self.catalog, self.index, None, meta)
        self.assertEqual(res.errors, {})
        self.lock = res.lock

    def run_check(self, lock, mode="mr"):
        return check_lock.check(self.text, lockfile.dump(lock), self.catalog, self.index, None, mode)

    def block(self, lock):
        return lock["entries"][0]["ocp"]

    def test_ocp_lock_passes(self):
        self.assertEqual(self.run_check(self.lock), [])

    def test_ocp_archive_hash_and_size_are_checked(self):
        lock = copy.deepcopy(self.lock)
        self.block(lock)["archives"][0]["size"] = 1
        found = self.run_check(lock, "build")
        self.assertEqual(codes(found), ["NOT_APPROVED"])
        self.assertIn("4000000", found[0].message)
        lock = copy.deepcopy(self.lock)
        self.block(lock)["archives"][0]["sha256"] = "12" * 32
        self.assertEqual(codes(self.run_check(lock, "build")), ["NOT_APPROVED"])

    def test_ocp_set_json_and_block_are_checked(self):
        lock = copy.deepcopy(self.lock)
        self.block(lock)["set_json"]["path"] = "ocp/ffffffffffff/set.json"
        self.assertEqual(codes(self.run_check(lock, "build")), ["NOT_APPROVED"])
        lock = copy.deepcopy(self.lock)
        del lock["entries"][0]["ocp"]
        self.assertEqual(codes(self.run_check(lock, "build")), ["LOCK_STALE"])

    def test_ocp_archive_of_another_catalog_entry_fails(self):
        self.edit_record(tai.OCP1, "other-entry")
        index = self.load()
        found = check_lock.check(self.text, lockfile.dump(self.lock), self.catalog, index, None, "build")
        self.assertEqual(codes(found), ["NOT_APPROVED"])
        self.assertIn("other-entry", found[0].message)

    def edit_record(self, sha, entry_id):
        import json
        path = os.path.join(self.bundles, "records", "sha256", sha[:2], sha, "drop-20261120-4-ocp", "33dd33dd33dd33dd.json")
        with open(path) as fh:
            doc = json.load(fh)
        doc["catalog_match"]["entry"] = entry_id
        self.write(path, doc)
        tai.git(self.bundles, "add", "-A")
        tai.git(self.bundles, "commit", "-q", "-m", "edit")
        commit = tai.git(self.bundles, "rev-parse", "HEAD")
        self.edit(sha, lambda e: e["vetting"].update(commit=commit))

    # ---- command line ----

    def lay_out(self):
        """A manifests checkout and main's lock folder, in the scratch folder."""
        work = os.path.join(self.tmp, "manifests")
        os.makedirs(os.path.join(work, "lockfiles"))
        self.manifest_path = os.path.join(work, "target-a.yaml")
        with open(self.manifest_path, "wb") as fh:
            fh.write(self.text)
        self.lock_path = os.path.join(work, "lockfiles", "target-a.resolved.yaml")
        with open(self.lock_path, "w", newline="\n") as fh:
            fh.write(lockfile.dump(self.lock))
        self.main_dir = os.path.join(self.tmp, "main-lockfiles")
        os.makedirs(self.main_dir)
        self.catalog_dir = os.path.join(self.tmp, "catalog")
        os.makedirs(self.catalog_dir)
        with open(os.path.join(self.catalog_dir, self.CID + ".yaml"), "w", newline="\n") as fh:
            yaml.safe_dump(self.catalog[self.CID], fh)

    def cli(self, mode, *extra):
        argv = ["--catalog", self.catalog_dir, "--index", self.promo, "--records", self.bundles, "--mode", mode]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = check_lock.main(argv + list(extra) + [self.manifest_path])
        return rc, out.getvalue()

    def test_cli_passes_a_good_lock_in_both_modes(self):
        self.lay_out()
        self.assertEqual(self.cli("mr", "--main-lock-dir", self.main_dir), (0, ""))
        self.assertEqual(self.cli("build"), (0, ""))

    def test_cli_prints_one_line_per_finding_and_exits_1(self):
        self.lay_out()
        lock = copy.deepcopy(self.lock)
        self.block(lock)["archives"][0]["size"] = 1
        with open(self.lock_path, "w", newline="\n") as fh:
            fh.write(lockfile.dump(lock))
        rc, out = self.cli("build")
        self.assertEqual(rc, 1)
        lines = out.splitlines()
        self.assertEqual(len(lines), 1, out)
        self.assertIn("NOT_APPROVED [openshift-mirror]", lines[0])
        self.assertIn("target-a.yaml", lines[0])

    def test_cli_missing_lock_uses_main(self):
        self.lay_out()
        os.remove(self.lock_path)
        self.assertEqual(self.cli("mr", "--main-lock-dir", self.main_dir), (0, ""))
        with open(os.path.join(self.main_dir, "target-a.resolved.yaml"), "w", newline="\n") as fh:
            fh.write(lockfile.dump(self.lock))
        rc, out = self.cli("mr", "--main-lock-dir", self.main_dir)
        self.assertEqual(rc, 1)
        self.assertIn("NO_LOCK", out)

    def test_cli_mr_mode_needs_a_main_lock_dir(self):
        self.lay_out()
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                self.cli("mr")
        self.assertEqual(ctx.exception.code, 2)

    def test_cli_unreadable_main_lock_is_a_finding(self):
        self.lay_out()
        os.remove(self.lock_path)
        with open(os.path.join(self.main_dir, "target-a.resolved.yaml"), "w") as fh:
            fh.write("entries: [unclosed")
        rc, out = self.cli("mr", "--main-lock-dir", self.main_dir)
        self.assertEqual(rc, 1)
        self.assertIn("LOCK_STALE", out)

    def test_cli_a_bad_index_is_reported(self):
        self.lay_out()
        self.edit(tai.OCP1, lambda e: e.pop("size_bytes"))
        rc, out = self.cli("build")
        self.assertEqual(rc, 1)
        self.assertIn("BAD_INDEX", out)

    def test_the_checker_never_touches_the_network_or_a_token(self):
        with open(os.path.join(os.path.dirname(HERE), "bin", "check_lock.py")) as fh:
            source = fh.read()
        for word in ("urllib", "http", "socket", "environ", "getenv", "TOKEN"):
            self.assertNotIn(word, source.replace("# ", ""), word)


class GitEnvironmentTests(tai.IndexCase):
    def test_a_git_variable_from_the_job_cannot_change_the_commit_in_the_header(self):
        # Ruling AK: GIT_DIR from a pipeline variable must not make git read another repo.
        with mock.patch.dict(os.environ, {"GIT_DIR": os.path.join(self.tmp, "nowhere")}):
            self.assertEqual(check_lock._commit(self.bundles), self.commit)


if __name__ == "__main__":
    unittest.main()
