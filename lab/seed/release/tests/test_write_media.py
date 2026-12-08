"""Tests for bin/write_media.py: the checks, the copy and the check on the media (story P1-F6-S3).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

Every test uses a temporary folder as the staging area and another as the media. The mount table is a
fake file, and `shutil.disk_usage` is patched. No test touches /media/transfer, and none runs git.
`sha256sum` is the real one from the release-tools image.
"""
import collections
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
SEED = os.path.dirname(HERE)
LAB = os.path.dirname(os.path.dirname(SEED))
sys.path.insert(0, os.path.join(SEED, "bin"))
import bundle_manifest  # noqa: E402
import gitops  # noqa: E402
import propose_locks  # noqa: E402
import write_media as wm  # noqa: E402

IN_LAB = os.path.isdir(os.path.join(LAB, "inventory"))
BUNDLE = "target-a-2026.12-1"
GIB = 1024 ** 3
Usage = collections.namedtuple("Usage", "total used free")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


def _snapshot(root):
    """Everything under `root`: path -> kind and content. Two snapshots are equal only if nothing changed."""
    out = {}
    for folder, dirs, names in os.walk(root):
        for name in dirs + names:
            path = os.path.join(folder, name)
            rel = os.path.relpath(path, root)
            if os.path.islink(path):
                out[rel] = ("link", os.readlink(path))
            elif os.path.isdir(path):
                out[rel] = ("dir", None)
            else:
                with open(path, "rb") as fh:
                    out[rel] = ("file", fh.read())
    return out


class FakeGit:
    """Stands in for gitops.Git. `record` is the text of builds/<bundle>.json, or an exception to raise."""

    def __init__(self, record=None, clone_error=None):
        self.record = record
        self.clone_error = clone_error
        self.calls = []

    def clone(self, url, dest, branch):
        self.calls.append(("clone", url, branch))
        if self.clone_error:
            raise self.clone_error

    def show(self, repo, rev, path):
        self.calls.append(("show", rev, path))
        if isinstance(self.record, Exception):
            raise self.record
        return self.record


class Base(unittest.TestCase):
    FILES = {"repos/a/one.rpm": b"first file\n", "repos/a/two.rpm": b"second\n", "images/x.tar": b"x" * 5000}

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wm-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.staging = os.path.join(self.tmp, "staging")
        self.mount = os.path.join(self.tmp, "media")
        self.info = os.path.join(self.tmp, "mountinfo")
        self.root = os.path.join(self.staging, BUNDLE)
        os.makedirs(self.mount)
        for rel, data in self.FILES.items():
            _put(os.path.join(self.root, rel), data)
        self.sums = bundle_manifest.write_sums(self.root)
        self.sealed = _sha(self.sums.encode())
        self.set_mountinfo("xfs")
        _put(os.path.join(self.mount, "MEDIA-ID"), b"m2\n")
        patch = mock.patch("write_media.shutil.disk_usage", return_value=Usage(100 * GIB, 0, 100 * GIB))
        self.usage = patch.start()
        self.addCleanup(patch.stop)
        self.lines = []
        self.runs = []

    # -- helpers --
    def set_mountinfo(self, *types, mount=None):
        mount = (mount or self.mount).replace(" ", "\\040")
        rows = ["22 1 8:1 / / rw - ext4 /dev/sda1 rw"]
        for n, kind in enumerate(types):
            rows.append("%d 22 0:%d / %s rw,relatime shared:%d - %s /dev/sdb rw" % (40 + n, 50 + n, mount, n, kind))
        rows.append("99 22 0:99 / %s/sub rw - tmpfs tmpfs rw" % mount)  # a different mount point
        with open(self.info, "w", encoding="utf-8") as fh:
            fh.write("\n".join(rows) + "\n")

    def fake_run(self, argv, **kw):
        self.runs.append((argv, kw))
        return subprocess.run(argv, capture_output=True, **kw)  # keep sha256sum's lines out of the test output

    def media(self, **kw):
        kw.setdefault("run", self.fake_run)
        kw.setdefault("say", self.lines.append)
        return wm.Media(self.staging, self.mount, mountinfo=self.info, **kw)

    def refuses(self, code, media=None, bundle=BUNDLE, sealed=None):
        """`check` raises `code`, and the media folder is exactly as it was."""
        media = media or self.media()
        before = _snapshot(self.mount)
        with self.assertRaises(wm.WriteError) as got:
            media.check(bundle, sealed or self.sealed)
        self.assertEqual(got.exception.code, code, str(got.exception))
        self.assertEqual(_snapshot(self.mount), before)
        return got.exception

    def set_manifest(self, text):
        with open(os.path.join(self.root, "BUNDLE-MANIFEST"), "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        self.sealed = _sha(text.encode())

    def staging_walk_fails(self):
        """Walking the staging folder raises an OSError. Walking anything else (the tests' own snapshots) works."""
        real = os.walk

        def walk(top, *a, **kw):
            if str(top).startswith(self.staging):
                raise OSError(5, "Input/output error")
            return real(top, *a, **kw)
        return mock.patch("write_media.os.walk", side_effect=walk)


class ErrorAndNameTests(unittest.TestCase):
    def test_codes_are_closed_and_str_has_code_and_message(self):
        self.assertEqual(len(wm.CODES), len(set(wm.CODES)))
        for code in ("BAD_NAME", "NOT_SEALED", "BAD_MANIFEST", "STAGING_DIFFERS", "NO_MEDIA", "MEDIA_NOT_EMPTY",
                     "NO_SPACE", "WRITE_FAILED", "MEDIA_CHECK", "PUSH_FAILED", "BAD_INPUT"):
            self.assertIn(code, wm.CODES)
        err = wm.WriteError("NO_SPACE", "too small")
        self.assertEqual((err.code, err.msg, str(err)), ("NO_SPACE", "too small", "NO_SPACE: too small"))
        with self.assertRaises(ValueError):
            wm.WriteError("SOMETHING_ELSE", "x")

    def test_constants(self):
        self.assertEqual(wm.COPY_BLOCK, 8 * 1024 ** 2)
        self.assertEqual(wm.SPACE_MARGIN, 1024 ** 3)
        self.assertEqual((wm.MEDIA_MOUNT, wm.MEDIA_USER), ("/media/transfer", "media-bot"))

    @unittest.skipUnless(IN_LAB, "the lab's inventory is not beside the seed")
    def test_media_mount_equals_the_inventory(self):
        with open(os.path.join(LAB, "inventory", "group_vars", "transfer_media.yml"), encoding="utf-8") as fh:
            self.assertEqual(wm.MEDIA_MOUNT, yaml.safe_load(fh)["transfer_media_mount"])

    def test_bad_name_is_refused(self):
        self.assertEqual(wm.valid_name(BUNDLE), BUNDLE)
        for bad in ("target-b-2026.12-1", "target-a-2026.12", "target-a-2026.12-1\n", "target-a-2026.12-1 ",
                    "x/target-a-2026.12-1", "target-a-26.12-1", "target-a-2026.12-"):
            with self.assertRaises(wm.WriteError) as got:
                wm.valid_name(bad)
            self.assertEqual(got.exception.code, "BAD_NAME", bad)
        with self.assertRaises(wm.WriteError) as got:
            wm.valid_name("target-a-2026.12-1\nINFO forged line " + "x" * 200)
        self.assertEqual(got.exception.code, "BAD_NAME")
        self.assertNotIn("\n", got.exception.msg)
        self.assertNotIn("\n", str(got.exception))
        self.assertLess(len(got.exception.msg), 200)  # the echoed value is cut
        with self.assertRaises(wm.WriteError) as got:
            wm.valid_name(None)
        self.assertEqual(got.exception.code, "BAD_NAME")


class ReadManifestTests(Base):
    def read(self, text):
        path = os.path.join(self.tmp, "m")
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        return wm.read_manifest(path)

    def test_good_manifest_in_file_order(self):
        rows = self.read(self.sums)
        self.assertEqual([p for _, p in rows], sorted(self.FILES))
        self.assertEqual(rows[0], (_sha(self.FILES["images/x.tar"]), "images/x.tar"))

    def test_each_hostile_manifest_is_refused(self):
        h = "a" * 64
        hostile = {
            "dotdot": "%s  ../x\n" % h, "inner dotdot": "%s  a/../b\n" % h, "absolute": "%s  /etc/x\n" % h,
            "backslash": "%s  a\\b\n" % h, "control char": "%s  a\x01b\n" % h, "carriage return": "%s  a\rb\n" % h,
            "tab": "%s  a\tb\n" % h, "empty path": "%s  \n" % h, "duplicate": "%s  a\n%s  a\n" % (h, h),
            "short hash": "%s  a\n" % ("a" * 63), "upper hash": "%s  a\n" % ("A" * 64), "one space": "%s a\n" % h,
            "empty": "", "blank line": "%s  a\n\n" % h, "no end of line": "%s  a" % h, "dot": "%s  ./a\n" % h,
            "double slash": "%s  a//b\n" % h, "trailing slash": "%s  a/\n" % h, "lists itself": "%s  BUNDLE-MANIFEST\n" % h,
            "not utf-8": None,
        }
        for label, text in hostile.items():
            with self.subTest(label):
                if text is None:
                    path = os.path.join(self.tmp, "m")
                    _put(path, b"\xff\xfe" + b"a" * 62 + b"  a\n")
                    with self.assertRaises(wm.WriteError) as got:
                        wm.read_manifest(path)
                else:
                    with self.assertRaises(wm.WriteError) as got:
                        self.read(text)
                self.assertEqual(got.exception.code, "BAD_MANIFEST")
                self.assertNotIn("\n", got.exception.msg)

    def test_unreadable_manifest_is_refused(self):
        with self.assertRaises(wm.WriteError) as got:
            wm.read_manifest(os.path.join(self.tmp, "nope"))
        self.assertEqual(got.exception.code, "BAD_MANIFEST")


class BuildRecordTests(Base):
    def record(self, **over):
        doc = {"bundle": BUNDLE, "state": "sealed", "manifest_sha256": "ab" * 32, "target": "target-a",
               "lock_commit": "c" * 40, "total_bytes": 10, "created": "2026-12-05T03:04:05Z"}
        doc.update(over)
        return json.dumps(doc)

    def read(self, git):
        return wm.read_build_record(git, "https://gitlab.example/supply-chain/release.git", BUNDLE,
                                    os.path.join(self.tmp, "work"))

    def test_a_sealed_record_is_returned(self):
        git = FakeGit(self.record())
        doc = self.read(git)
        self.assertEqual(doc["state"], "sealed")
        self.assertEqual(doc["manifest_sha256"], "ab" * 32)
        self.assertEqual(git.calls[0], ("clone", "https://gitlab.example/supply-chain/release.git", "builds"))
        self.assertEqual(git.calls[1][2], "builds/%s.json" % BUNDLE)

    def test_record_not_sealed_states(self):
        cases = {
            "clone fails": FakeGit(clone_error=gitops.GitError("git clone failed (exit 128): no branch")),
            "record absent": FakeGit(gitops.NoSuchPath("builds/x.json is not at HEAD")),
            "git fault on show": FakeGit(gitops.GitError("git show failed")),
            "bad json": FakeGit("{not json"),
            "json is a list": FakeGit("[]"),
            "state building": FakeGit(self.record(state="building")),
            "state missing": FakeGit(json.dumps({"bundle": BUNDLE, "manifest_sha256": "ab" * 32})),
            "other bundle": FakeGit(self.record(bundle="target-a-2026.12-2")),
            "hash not hex": FakeGit(self.record(manifest_sha256="z" * 64)),
            "hash short": FakeGit(self.record(manifest_sha256="ab" * 31)),
            "hash upper": FakeGit(self.record(manifest_sha256="AB" * 32)),
            "hash missing": FakeGit(json.dumps({"bundle": BUNDLE, "state": "sealed"})),
            "hash not text": FakeGit(self.record(manifest_sha256=7)),
        }
        for label, git in cases.items():
            with self.subTest(label):
                with self.assertRaises(wm.WriteError) as got:
                    self.read(git)
                self.assertEqual(got.exception.code, "NOT_SEALED")
                self.assertNotIn("\n", got.exception.msg)

    def test_a_bad_name_never_reaches_git(self):
        git = FakeGit(self.record())
        with self.assertRaises(wm.WriteError) as got:
            wm.read_build_record(git, "https://x/y.git", "../etc", os.path.join(self.tmp, "work"))
        self.assertEqual(got.exception.code, "BAD_NAME")
        self.assertEqual(git.calls, [])


class ExtraListTests(Base):
    """An extra list `BUNDLE-MANIFEST.sha384` beside BUNDLE-MANIFEST (P2-F9-S1 R8)."""

    def setUp(self):
        super().setUp()
        bundle_manifest.write_sums(self.root, "sha384")  # first: BUNDLE-MANIFEST lists it
        self.sums = bundle_manifest.write_sums(self.root)
        self.sealed = _sha(self.sums.encode())

    def on_media(self, edit=None):
        """Copy staging to a folder by hand, then run the media check on it. Portable: no fsync or fadvise."""
        partial = os.path.join(self.tmp, "onmedia")
        shutil.copytree(self.root, partial)
        if edit:
            edit(partial)
        self.media()._check_on_media(partial, self.sealed)
        return partial

    def test_staging_passes_and_the_list_is_in_the_rows(self):
        rows = self.media().check(BUNDLE, self.sealed)
        self.assertIn("BUNDLE-MANIFEST.sha384", [p for _, p in rows])

    def test_a_missing_extra_list_is_staging_differs(self):
        os.remove(os.path.join(self.root, "BUNDLE-MANIFEST.sha384"))
        self.refuses("STAGING_DIFFERS")

    @unittest.skipUnless(shutil.which("sha384sum"), "sha384sum is not installed on this host")
    def test_the_media_check_runs_sha384sum_and_passes(self):
        self.on_media()
        calls = [argv for argv, _ in self.runs if argv[0] == "sha384sum"]
        self.assertEqual(calls, [["sha384sum", "--check", "--strict", "--quiet", "BUNDLE-MANIFEST.sha384"]])

    @unittest.skipUnless(shutil.which("sha384sum"), "sha384sum is not installed on this host")
    def test_an_edited_extra_list_fails_the_media_check(self):
        def edit(partial):
            path = os.path.join(partial, "BUNDLE-MANIFEST.sha384")
            with open(path, encoding="utf-8") as fh:
                lines = fh.read().splitlines()
            lines[0] = "0" * 96 + lines[0][96:]
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("\n".join(lines) + "\n")
        with self.assertRaises(wm.WriteError) as got:
            self.on_media(edit)
        self.assertEqual(got.exception.code, "MEDIA_CHECK")
        self.assertIn("sha256sum", got.exception.msg)  # BUNDLE-MANIFEST lists the list, so SHA-256 sees it first

    @unittest.skipUnless(shutil.which("sha384sum"), "sha384sum is not installed on this host")
    def test_an_edit_that_fools_sha256_still_fails_sha384(self):
        def edit(partial):
            path = os.path.join(partial, "BUNDLE-MANIFEST.sha384")
            with open(path, encoding="utf-8") as fh:
                lines = fh.read().splitlines()
            lines[0] = "0" * 96 + lines[0][96:]
            data = ("\n".join(lines) + "\n").encode()
            _put(path, data)
            sums = os.path.join(partial, "BUNDLE-MANIFEST")
            with open(sums, encoding="utf-8") as fh:
                rows = fh.read().splitlines()
            rows = ["%s  BUNDLE-MANIFEST.sha384" % _sha(data) if r.endswith("  BUNDLE-MANIFEST.sha384") else r
                    for r in rows]
            _put(sums, ("\n".join(rows) + "\n").encode())
        with self.assertRaises(wm.WriteError) as got:
            self.on_media(edit)
        self.assertEqual(got.exception.code, "MEDIA_CHECK")
        self.assertIn("sha384sum", got.exception.msg)

    def test_a_missing_sha384sum_is_media_check(self):
        def broken(argv, **kw):
            if argv[0] == "sha384sum":
                raise FileNotFoundError("sha384sum")
            return subprocess.run(argv, capture_output=True, **kw)
        with self.assertRaises(wm.WriteError) as got:
            partial = os.path.join(self.tmp, "onmedia")
            shutil.copytree(self.root, partial)
            self.media(run=broken)._check_on_media(partial, self.sealed)
        self.assertEqual(got.exception.code, "MEDIA_CHECK")

    @unittest.skipUnless(shutil.which("sha384sum") and hasattr(os, "posix_fadvise"),
                         "needs sha384sum and a Linux host (fsync and fadvise)")
    def test_a_whole_write_copies_and_checks_the_list(self):
        media = self.media()
        rows = media.check(BUNDLE, self.sealed)
        media.write(BUNDLE, rows, self.sealed)
        self.assertTrue(os.path.isfile(os.path.join(self.mount, BUNDLE, "BUNDLE-MANIFEST.sha384")))
        self.assertEqual([a[0] for a, _ in self.runs], ["sha256sum", "sha384sum"])

    def test_a_bundle_without_the_list_runs_no_extra_check(self):
        bundle_manifest.write_sums(self.root)  # fresh list, but the .sha384 file is still there
        os.remove(os.path.join(self.root, "BUNDLE-MANIFEST.sha384"))
        self.sums = bundle_manifest.write_sums(self.root)
        self.sealed = _sha(self.sums.encode())
        self.on_media()
        self.assertEqual([a[0] for a, _ in self.runs], ["sha256sum"])


class CheckTests(Base):
    def test_a_good_bundle_passes_and_returns_the_manifest(self):
        before = _snapshot(self.mount)
        rows = self.media().check(BUNDLE, self.sealed)
        self.assertEqual([p for _, p in rows], sorted(self.FILES))
        self.assertEqual(_snapshot(self.mount), before)

    def test_manifest_hash_differs_from_record(self):
        self.refuses("NOT_SEALED", sealed="0" * 64)

    def test_missing_manifest_or_folder_is_not_sealed(self):
        os.unlink(os.path.join(self.root, "BUNDLE-MANIFEST"))
        self.refuses("NOT_SEALED")
        shutil.rmtree(self.root)
        self.refuses("NOT_SEALED")

    def test_manifest_paths_are_checked(self):
        h = "a" * 64
        for text in ("%s  ../x\n" % h, "%s  /etc/x\n" % h, "%s  a\\b\n" % h, "%s  a\nb\n" % h,
                     "%s  a\n%s  a\n" % (h, h), "%s  a\x07\n" % h):
            with self.subTest(text):
                self.set_manifest(text)
                self.refuses("BAD_MANIFEST")

    def test_staging_extra_file_and_symlink(self):
        extra = os.path.join(self.root, "repos", "a", "extra.rpm")
        _put(extra, b"not listed")
        self.refuses("STAGING_DIFFERS")
        os.unlink(extra)
        os.symlink("one.rpm", extra)
        self.refuses("STAGING_DIFFERS")
        os.unlink(extra)
        self.media().check(BUNDLE, self.sealed)  # back to good

    def test_staging_symlinks_in_place_of_listed_things(self):
        listed = os.path.join(self.root, "repos", "a", "two.rpm")
        os.unlink(listed)
        os.symlink("one.rpm", listed)
        self.refuses("STAGING_DIFFERS")
        os.unlink(listed)
        _put(listed, self.FILES["repos/a/two.rpm"])
        os.symlink("repos", os.path.join(self.root, "linked-folder"))
        self.refuses("STAGING_DIFFERS")

    def test_listed_file_missing(self):
        os.unlink(os.path.join(self.root, "repos", "a", "one.rpm"))
        self.refuses("STAGING_DIFFERS")

    def test_empty_folders_in_staging_are_fine(self):
        os.makedirs(os.path.join(self.root, "empty"))
        self.assertEqual(len(self.media().check(BUNDLE, self.sealed)), len(self.FILES))

    def test_plain_folder_is_no_media(self):
        self.set_mountinfo("tmpfs")
        self.refuses("NO_MEDIA")
        with open(self.info, "w", encoding="utf-8") as fh:
            fh.write("22 1 8:1 / / rw - ext4 /dev/sda1 rw\n")
        self.refuses("NO_MEDIA")
        os.unlink(self.info)  # the table can't be read at all
        self.refuses("NO_MEDIA")

    def test_xfs_mount_passes(self):
        self.set_mountinfo("tmpfs", "xfs")
        self.media().check(BUNDLE, self.sealed)
        self.set_mountinfo("xfs", "tmpfs")
        self.refuses("NO_MEDIA")
        self.set_mountinfo("ext4")
        self.refuses("NO_MEDIA")

    def test_mount_point_escapes_and_neighbours(self):
        spaced = os.path.join(self.tmp, "my media")
        os.makedirs(spaced)
        _put(os.path.join(spaced, "MEDIA-ID"), b"m2\n")
        self.set_mountinfo("xfs", mount=spaced)
        media = wm.Media(self.staging, spaced, mountinfo=self.info, run=self.fake_run)
        media.check(BUNDLE, self.sealed)
        # an entry only for a folder under the mount point doesn't count
        with open(self.info, "w", encoding="utf-8") as fh:
            fh.write("99 22 0:99 / %s/sub rw - xfs /dev/sdb rw\n" % self.mount)
        self.refuses("NO_MEDIA")

    def test_wrong_media_id(self):
        _put(os.path.join(self.mount, "MEDIA-ID"), b"m1\n")
        self.refuses("NO_MEDIA")
        _put(os.path.join(self.mount, "MEDIA-ID"), b"m2 extra\n")
        self.refuses("NO_MEDIA")
        os.unlink(os.path.join(self.mount, "MEDIA-ID"))
        self.refuses("NO_MEDIA")
        _put(os.path.join(self.mount, "MEDIA-ID"), b"m2\n")
        self.media().check(BUNDLE, self.sealed)
        _put(os.path.join(self.mount, "MEDIA-ID"), b"m2")  # no new line is also m2
        self.media().check(BUNDLE, self.sealed)
        _put(os.path.join(self.mount, "MEDIA-ID"), b"m3\n")
        self.media(media_id="m3").check(BUNDLE, self.sealed)

    def test_media_not_empty(self):
        old = os.path.join(self.mount, "target-a-2026.11-3")
        _put(os.path.join(old, "f"), b"old bundle")
        self.refuses("MEDIA_NOT_EMPTY")
        shutil.rmtree(old)
        other = os.path.join(self.mount, "target-a-2026.12-2.partial")
        os.makedirs(other)
        self.refuses("MEDIA_NOT_EMPTY")
        os.rmdir(other)
        same = os.path.join(self.mount, BUNDLE + ".partial")
        _put(same, b"a file of that name")
        self.refuses("MEDIA_NOT_EMPTY")
        os.unlink(same)
        os.makedirs(os.path.join(self.tmp, "elsewhere"))
        os.symlink(os.path.join(self.tmp, "elsewhere"), same)
        self.refuses("MEDIA_NOT_EMPTY")
        self.assertTrue(os.path.islink(same))
        os.unlink(same)
        _put(os.path.join(self.mount, "stray.txt"), b"x")
        self.refuses("MEDIA_NOT_EMPTY")
        os.unlink(os.path.join(self.mount, "stray.txt"))
        self.media().check(BUNDLE, self.sealed)

    def test_no_space(self):
        size = sum(len(d) for d in self.FILES.values()) + len(self.sums)
        self.usage.return_value = Usage(100 * GIB, 0, size + GIB - 1)
        self.refuses("NO_SPACE")
        self.usage.return_value = Usage(100 * GIB, 0, size + GIB)
        self.media().check(BUNDLE, self.sealed)

    def test_refused_run_leaves_stale_partial(self):
        stale = os.path.join(self.mount, BUNDLE + ".partial")
        _put(os.path.join(stale, "old", "f"), b"left by a killed run")
        self.usage.return_value = Usage(100 * GIB, 0, 10)
        self.refuses("NO_SPACE")
        self.assertEqual(_snapshot(stale), {"old": ("dir", None), os.path.join("old", "f"): ("file", b"left by a killed run")})


class WriteTests(Base):
    def go(self, **kw):
        media = self.media(**kw)
        rows = media.check(BUNDLE, self.sealed)
        return media, media.write(BUNDLE, rows, self.sealed)

    def final(self):
        return os.path.join(self.mount, BUNDLE)

    def partial(self):
        return self.final() + ".partial"

    def test_good_write(self):
        _, out = self.go()
        self.assertTrue(os.path.isdir(self.final()))
        self.assertFalse(os.path.lexists(self.partial()))
        self.assertEqual(sorted(os.listdir(self.mount)), ["MEDIA-ID", BUNDLE])
        for rel, data in self.FILES.items():
            with open(os.path.join(self.final(), rel), "rb") as fh:
                self.assertEqual(fh.read(), data)
        with open(os.path.join(self.final(), "BUNDLE-MANIFEST"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), self.sums)
        calls = [(argv, kw) for argv, kw in self.runs if argv[0] == "sha256sum"]
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], ["sha256sum", "--check", "--strict", "--quiet", "BUNDLE-MANIFEST"])
        self.assertEqual(calls[0][1]["cwd"], self.partial())
        self.assertEqual(out, {"size_bytes": sum(len(d) for d in self.FILES.values()) + len(self.sums.encode()),
                               "files": len(self.FILES) + 1, "manifest_sha256": self.sealed})
        self.assertFalse([l for l in self.lines if l.startswith("INFO removed")])  # no stale folder to remove
        with open(os.path.join(self.mount, "MEDIA-ID"), "rb") as fh:
            self.assertEqual(fh.read(), b"m2\n")

    def test_the_copy_reads_in_blocks(self):
        with mock.patch("write_media.COPY_BLOCK", 7):
            self.go()
        with open(os.path.join(self.final(), "images", "x.tar"), "rb") as fh:
            self.assertEqual(fh.read(), self.FILES["images/x.tar"])

    def test_each_file_is_synced_and_dropped_from_the_cache(self):
        with mock.patch("write_media.os.fsync") as fsync, mock.patch("write_media.os.posix_fadvise") as fadvise, \
                mock.patch("write_media.os.sync") as sync:
            self.go()
        self.assertGreaterEqual(fsync.call_count, len(self.FILES) + 1)  # each file, then the folder
        self.assertEqual(fadvise.call_count, len(self.FILES) + 1)
        for call in fadvise.call_args_list:
            self.assertEqual(call.args[1:], (0, 0, os.POSIX_FADV_DONTNEED))
        self.assertEqual(sync.call_count, 1)

    def test_stale_same_name_partial_is_removed(self):
        stale = self.partial()
        _put(os.path.join(stale, "repos", "a", "one.rpm"), b"half written")
        _put(os.path.join(stale, "leftover"), b"x")
        media = self.media()
        rows = media.check(BUNDLE, self.sealed)
        self.assertTrue(os.path.isdir(stale))  # check changes nothing
        media.write(BUNDLE, rows, self.sealed)
        self.assertFalse(os.path.lexists(stale))
        self.assertFalse(os.path.lexists(os.path.join(self.final(), "leftover")))
        with open(os.path.join(self.final(), "repos", "a", "one.rpm"), "rb") as fh:
            self.assertEqual(fh.read(), self.FILES["repos/a/one.rpm"])
        with open(os.path.join(self.mount, "MEDIA-ID"), "rb") as fh:
            self.assertEqual(fh.read(), b"m2\n")
        self.assertTrue(any(line.startswith("INFO removed") and BUNDLE + ".partial" in line for line in self.lines), self.lines)

    def test_changed_byte_fails(self):
        def flip(partial):
            path = os.path.join(partial, "repos", "a", "two.rpm")
            with open(path, "r+b") as fh:
                fh.write(b"X")
        media = self.media(after_copy=flip)
        rows = media.check(BUNDLE, self.sealed)
        with self.assertRaises(wm.WriteError) as got:
            media.write(BUNDLE, rows, self.sealed)
        self.assertEqual(got.exception.code, "MEDIA_CHECK")
        self.assertEqual(sorted(os.listdir(self.mount)), ["MEDIA-ID"])

    def test_manifest_swapped_is_media_check(self):
        def swap(partial):
            data = b"a different file\n"
            _put(os.path.join(partial, "repos", "a", "one.rpm"), data)
            path = os.path.join(partial, "BUNDLE-MANIFEST")
            with open(path, encoding="utf-8") as fh:
                lines = fh.read().splitlines()
            lines = ["%s  repos/a/one.rpm" % _sha(data) if l.endswith("  repos/a/one.rpm") else l for l in lines]
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write("\n".join(lines) + "\n")
        media = self.media(after_copy=swap)
        rows = media.check(BUNDLE, self.sealed)
        with self.assertRaises(wm.WriteError) as got:
            media.write(BUNDLE, rows, self.sealed)
        self.assertEqual(got.exception.code, "MEDIA_CHECK")
        self.assertIn("BUNDLE-MANIFEST", got.exception.msg)
        # sha256sum itself passed: the run happened and the swap is what was caught
        self.assertEqual(len([1 for argv, _ in self.runs if argv[0] == "sha256sum"]), 1)
        self.assertEqual(sorted(os.listdir(self.mount)), ["MEDIA-ID"])

    def test_sha256sum_failing_to_run_is_media_check(self):
        def broken(argv, **kw):
            raise FileNotFoundError("sha256sum")
        media = self.media(run=broken)
        rows = media.check(BUNDLE, self.sealed)
        with self.assertRaises(wm.WriteError) as got:
            media.write(BUNDLE, rows, self.sealed)
        self.assertEqual(got.exception.code, "MEDIA_CHECK")
        self.assertEqual(sorted(os.listdir(self.mount)), ["MEDIA-ID"])

    def test_failure_removes_partial(self):
        real = os.fsync
        seen = []

        def flaky(fd):
            seen.append(fd)
            if len(seen) == 2:
                raise OSError(5, "Input/output error")
            return real(fd)
        media = self.media()
        rows = media.check(BUNDLE, self.sealed)
        with mock.patch("write_media.os.fsync", side_effect=flaky):
            with self.assertRaises(wm.WriteError) as got:
                media.write(BUNDLE, rows, self.sealed)
        self.assertEqual(got.exception.code, "WRITE_FAILED")
        self.assertIn("Input/output error", got.exception.msg)
        self.assertEqual(sorted(os.listdir(self.mount)), ["MEDIA-ID"])

    def test_a_stale_folder_that_cannot_be_removed_is_write_failed(self):
        _put(os.path.join(self.partial(), "f"), b"x")
        media = self.media()
        rows = media.check(BUNDLE, self.sealed)
        with mock.patch("write_media.shutil.rmtree", side_effect=OSError(13, "Permission denied")):
            with self.assertRaises(wm.WriteError) as got:
                media.write(BUNDLE, rows, self.sealed)
        self.assertEqual(got.exception.code, "WRITE_FAILED")

    def test_a_listed_file_vanishing_after_check_is_write_failed(self):
        media = self.media()
        rows = media.check(BUNDLE, self.sealed)
        os.unlink(os.path.join(self.root, "repos", "a", "one.rpm"))
        with self.assertRaises(wm.WriteError) as got:
            media.write(BUNDLE, rows, self.sealed)
        self.assertEqual(got.exception.code, "WRITE_FAILED")
        self.assertEqual(sorted(os.listdir(self.mount)), ["MEDIA-ID"])

    def test_a_folder_fsync_fault_after_the_rename_keeps_the_checked_bundle(self):
        real = os.fsync
        count = []

        def last_fails(fd):
            count.append(1)
            if len(count) == len(self.FILES) + 2:  # the folder's sync is the one after every file
                raise OSError(5, "Input/output error")
            return real(fd)
        media = self.media()
        rows = media.check(BUNDLE, self.sealed)
        with mock.patch("write_media.os.fsync", side_effect=last_fails):
            with self.assertRaises(wm.WriteError) as got:
                media.write(BUNDLE, rows, self.sealed)
        self.assertEqual(got.exception.code, "WRITE_FAILED")
        self.assertIn("do not move", got.exception.msg.lower())
        self.assertTrue(os.path.isdir(self.final()))  # the job never erases a checked bundle
        self.assertFalse(os.path.lexists(self.partial()))



class ReviewFixTests(Base):
    """Three fixes the review of the copy asked for."""

    def test_write_rechecks_the_mount(self):
        media = self.media()
        rows = media.check(BUNDLE, self.sealed)
        self.set_mountinfo()  # the media detached after the check: the path is a plain folder again
        before = _snapshot(self.mount)
        with self.assertRaises(wm.WriteError) as got:
            media.write(BUNDLE, rows, self.sealed)
        self.assertEqual(got.exception.code, "NO_MEDIA")
        self.assertFalse(got.exception.on_media)
        self.assertEqual(_snapshot(self.mount), before)  # nothing was written
        self.assertEqual([r for r in self.runs if r[0][0] == "sha256sum"], [])

    def test_write_rechecks_the_media_id(self):
        media = self.media()
        rows = media.check(BUNDLE, self.sealed)
        _put(os.path.join(self.mount, "MEDIA-ID"), b"m1\n")  # another drive took the place
        with self.assertRaises(wm.WriteError) as got:
            media.write(BUNDLE, rows, self.sealed)
        self.assertEqual(got.exception.code, "NO_MEDIA")
        self.assertEqual(sorted(os.listdir(self.mount)), ["MEDIA-ID"])

    def test_oserror_from_the_media_side_of_check_is_no_media(self):
        self.usage.side_effect = OSError(5, "Input/output error")
        self.assertEqual(self.refuses("NO_MEDIA").on_media, False)

    def test_oserror_from_listing_the_media_is_no_media(self):
        with mock.patch("write_media.os.listdir", side_effect=OSError(5, "Input/output error")):
            self.refuses("NO_MEDIA")

    def test_oserror_from_the_staging_walk_is_staging_differs(self):
        with self.staging_walk_fails():
            self.refuses("STAGING_DIFFERS")

    def test_a_staging_file_vanishing_during_the_size_sum_is_staging_differs(self):
        real = os.lstat
        seen = []

        def vanishes(path, *a, **kw):
            if str(path).endswith("two.rpm"):
                seen.append(path)
                if len(seen) == 2:  # the walk's look passes, the size sum's look fails
                    raise FileNotFoundError(2, "gone")
            return real(path, *a, **kw)
        with mock.patch("write_media.os.lstat", side_effect=vanishes):
            self.refuses("STAGING_DIFFERS")

    def test_a_failure_after_the_rename_says_the_bundle_is_on_the_media(self):
        real = os.fsync
        count = []

        def last_fails(fd):
            count.append(1)
            if len(count) == len(self.FILES) + 2:
                raise OSError(5, "Input/output error")
            return real(fd)
        media = self.media()
        rows = media.check(BUNDLE, self.sealed)
        with mock.patch("write_media.os.fsync", side_effect=last_fails):
            with self.assertRaises(wm.WriteError) as got:
                media.write(BUNDLE, rows, self.sealed)
        self.assertEqual(got.exception.code, "WRITE_FAILED")
        self.assertTrue(got.exception.on_media)

    def test_every_other_failure_leaves_on_media_false(self):
        self.assertFalse(wm.WriteError("WRITE_FAILED", "x").on_media)
        self.assertTrue(wm.WriteError("WRITE_FAILED", "x", on_media=True).on_media)
        media = self.media(after_copy=lambda partial: _put(os.path.join(partial, "images", "x.tar"), b"changed"))
        rows = media.check(BUNDLE, self.sealed)
        with self.assertRaises(wm.WriteError) as got:
            media.write(BUNDLE, rows, self.sealed)
        self.assertEqual((got.exception.code, got.exception.on_media), ("MEDIA_CHECK", False))


NOW = datetime(2026, 12, 3, 15, 4, 5, tzinfo=timezone.utc)
URL = "https://git.lab"
RESULT = {"size_bytes": 1234, "files": 4, "manifest_sha256": "b" * 64}
ENV = {"BUNDLE": BUNDLE, "MEDIA_BOT_TOKEN": "mediatoken-123", "CI_JOB_TOKEN": "jobtoken-456", "CI_SERVER_URL": URL,
       "CI_PROJECT_PATH": "supply-chain/release", "CI_PIPELINE_URL": URL + "/supply-chain/release/-/pipelines/7",
       "CI_JOB_ID": "42", "GITLAB_USER_LOGIN": "joe"}


class RecordTests(unittest.TestCase):
    def test_record_fields(self):
        path, body = wm.record(BUNDLE, RESULT, ENV, NOW, URL)
        self.assertEqual(path, "transfers/%s/20261203T150405Z.json" % BUNDLE)
        self.assertEqual(body, {
            "schema": 1, "bundle": BUNDLE, "manifest_sha256": "b" * 64, "size_bytes": 1234, "files": 4, "media": "m2",
            "media_check": "sha256sum -c passed", "written_at": "2026-12-03T15:04:05Z", "operator": "joe",
            "pipeline": ENV["CI_PIPELINE_URL"], "job": "42",
            "next": "Move-TransferMedia.ps1 -Media m2 -To tgta-import01"})
        json.dumps(body)  # it is plain JSON

    def test_the_stamp_is_in_utc(self):
        local = datetime(2026, 12, 3, 10, 4, 5, tzinfo=timezone(timedelta(hours=-5)))
        path, body = wm.record(BUNDLE, RESULT, ENV, local, URL)
        self.assertTrue(path.endswith("/20261203T150405Z.json"))
        self.assertEqual(body["written_at"], "2026-12-03T15:04:05Z")

    def test_record_shape_checks(self):
        names = {"GITLAB_USER_LOGIN": "operator", "CI_PIPELINE_URL": "pipeline", "CI_JOB_ID": "job"}

        def field(name, value):
            _, body = wm.record(BUNDLE, RESULT, dict(ENV, **{name: value}), NOW, URL)
            return body[names[name]]
        for bad in ("jo e", "", "-joe", "jo\ne", "joe\n", "a/b", "jo<e"):
            self.assertIsNone(field("GITLAB_USER_LOGIN", bad), repr(bad))
        for good in ("joe", "j.o-e_9", "_x"):
            self.assertEqual(field("GITLAB_USER_LOGIN", good), good)
        for bad in ("https://other.example/p/-/pipelines/1", URL + "evil/x", URL, URL + "/p/-/pipelines/1 2",
                    URL + "/p/\n/1", "", "http://git.lab/p/1"):
            self.assertIsNone(field("CI_PIPELINE_URL", bad), repr(bad))
        good = URL + "/supply-chain/release/-/pipelines/9"
        self.assertEqual(field("CI_PIPELINE_URL", good), good)
        for bad in ("12x", "", "-1", "1 2", "4\n", "٤٢"):  # the last is Arabic-Indic digits
            self.assertIsNone(field("CI_JOB_ID", bad), repr(bad))
        self.assertEqual(field("CI_JOB_ID", "123"), "123")

    def test_missing_values_are_null(self):
        env = {k: v for k, v in ENV.items() if k not in ("GITLAB_USER_LOGIN", "CI_PIPELINE_URL", "CI_JOB_ID")}
        _, body = wm.record(BUNDLE, RESULT, env, NOW, URL)
        self.assertEqual((body["operator"], body["pipeline"], body["job"]), (None, None, None))

    def test_a_bad_name_has_no_record(self):
        with self.assertRaises(wm.WriteError) as got:
            wm.record("../x", RESULT, ENV, NOW, URL)
        self.assertEqual(got.exception.code, "BAD_NAME")


class LedgerGit:
    """Stands in for gitops.Git for the builds read and the transfers push.

    `refuse` is how many pushes the lease refuses before one is accepted (or -1 for all of them).
    `error` is raised by every push. `clone_error` is raised by a clone, and only for `clone_error_user` when set.
    """
    TIP = "c" * 40

    def __init__(self, token=None, user=None, workdir=None, record=None, refuse=0, error=None, clone_error=None,
                 clone_error_user=None):
        self.token, self.user, self.workdir, self.record = token, user, workdir, record
        self.refuse, self.error, self.clone_error, self.clone_error_user = refuse, error, clone_error, clone_error_user
        self.calls, self.dests, self.commits = [], [], []

    def clone(self, url, dest, branch):
        self.calls.append(("clone", url, branch))
        self.dests.append(dest)
        if self.clone_error and self.clone_error_user in (None, self.user):
            raise self.clone_error
        os.makedirs(dest, exist_ok=True)

    def show(self, repo, rev, path):
        self.calls.append(("show", rev, path))
        if isinstance(self.record, Exception):
            raise self.record
        return self.record

    def head(self, repo, rev="HEAD"):
        self.calls.append(("head", rev))
        return self.TIP

    def commit(self, repo, message, author, trailers):
        files = {}
        for folder, _, names in os.walk(repo):
            for name in names:
                full = os.path.join(folder, name)
                with open(full, "rb") as fh:
                    files[os.path.relpath(full, repo).replace(os.sep, "/")] = fh.read()
        self.calls.append(("commit", author))
        self.commits.append({"message": message, "author": author, "trailers": trailers, "files": files})
        return "d" * 40

    def push_force_with_lease(self, repo, branch, expect):
        self.calls.append(("push", branch, expect))
        if self.refuse:
            if self.refuse > 0:
                self.refuse -= 1
            raise gitops.PushRefused("refused")
        if self.error:
            raise self.error

    def kinds(self, name):
        return [c for c in self.calls if c[0] == name]


class LedgerTests(unittest.TestCase):
    PATH = "transfers/%s/20261203T150405Z.json" % BUNDLE
    REPO = URL + "/supply-chain/release.git"

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wm-ledger-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        _, self.body = wm.record(BUNDLE, RESULT, ENV, NOW, URL)

    def ledger(self, **kw):
        git = LedgerGit(workdir=self.tmp, **kw)
        return git, wm.Ledger(git, self.REPO)

    def test_push_shape(self):
        git, ledger = self.ledger()
        ledger.push(self.PATH, self.body)
        self.assertEqual(git.calls, [("clone", self.REPO, "transfers"), ("head", "HEAD"),
                                     ("commit", "media-bot <media-bot@noreply.vet-git01>"),
                                     ("push", "transfers", LedgerGit.TIP)])
        commit = git.commits[0]
        self.assertEqual(commit["author"], "media-bot <media-bot@noreply.vet-git01>")
        self.assertEqual(list(commit["files"]), [self.PATH])  # one new file, nothing else
        self.assertEqual(json.loads(commit["files"][self.PATH]), self.body)
        self.assertTrue(commit["files"][self.PATH].endswith(b"\n"))
        self.assertIn(BUNDLE, commit["message"])
        self.assertEqual(os.listdir(self.tmp), [])  # the clone folder is gone

    def test_another_branch_name_is_used_as_given(self):
        git = LedgerGit(workdir=self.tmp)
        wm.Ledger(git, "u", branch="elsewhere").push(self.PATH, self.body)
        self.assertEqual(git.kinds("clone"), [("clone", "u", "elsewhere")])
        self.assertEqual(git.kinds("push"), [("push", "elsewhere", LedgerGit.TIP)])

    def test_push_retries_then_fails(self):
        git, ledger = self.ledger(refuse=-1)
        with self.assertRaises(wm.WriteError) as got:
            ledger.push(self.PATH, self.body)
        self.assertEqual(got.exception.code, "PUSH_FAILED")
        self.assertEqual(wm.PUSH_TRIES, 3)
        self.assertEqual(len(git.kinds("clone")), 3)
        self.assertEqual(len(git.kinds("push")), 3)
        self.assertEqual(len(set(git.dests)), 3)  # a fresh clone each time

    def test_one_refusal_then_success_passes_on_try_two(self):
        git, ledger = self.ledger(refuse=1)
        ledger.push(self.PATH, self.body)
        self.assertEqual(len(git.kinds("clone")), 2)
        self.assertEqual(len(git.kinds("push")), 2)

    def test_another_git_fault_is_push_failed_at_once(self):
        git, ledger = self.ledger(error=gitops.GitError("git push failed (exit 1): denied"))
        with self.assertRaises(wm.WriteError) as got:
            ledger.push(self.PATH, self.body)
        self.assertEqual(got.exception.code, "PUSH_FAILED")
        self.assertIn("denied", got.exception.msg)
        self.assertEqual(len(git.kinds("clone")), 1)

    def test_a_failed_clone_is_push_failed_at_once(self):
        git, ledger = self.ledger(clone_error=gitops.GitError("git clone failed: no branch transfers"))
        with self.assertRaises(wm.WriteError) as got:
            ledger.push(self.PATH, self.body)
        self.assertEqual(got.exception.code, "PUSH_FAILED")
        self.assertEqual(git.kinds("push"), [])
        self.assertEqual(os.listdir(self.tmp), [])

    def test_a_file_fault_is_push_failed(self):
        git, ledger = self.ledger()
        with mock.patch("write_media.open", side_effect=OSError(28, "No space left"), create=True):
            with self.assertRaises(wm.WriteError) as got:
                ledger.push(self.PATH, self.body)
        self.assertEqual(got.exception.code, "PUSH_FAILED")
        self.assertEqual(git.kinds("push"), [])

    def test_a_work_folder_fault_is_push_failed(self):
        git, ledger = self.ledger()
        with mock.patch("write_media.tempfile.mkdtemp", side_effect=OSError(28, "No space left")):
            with self.assertRaises(wm.WriteError) as got:
                ledger.push(self.PATH, self.body)
        self.assertEqual(got.exception.code, "PUSH_FAILED")
        self.assertEqual(git.calls, [])  # nothing was cloned or pushed


class FakeMedia:
    """Stands in for Media. `log` is shared, so a test sees the order of calls."""

    def __init__(self, log, check_error=None, write_error=None, leak=None, say=None):
        self.log, self.check_error, self.write_error, self.leak, self.say = log, check_error, write_error, leak, say

    def check(self, bundle, sealed):
        self.log.append(("check", bundle, sealed))
        if self.leak:
            self.say("INFO the media said " + self.leak)
        if self.check_error:
            raise self.check_error
        return [("a" * 64, "one")]

    def write(self, bundle, manifest, sealed):
        self.log.append(("write", bundle, manifest, sealed))
        if self.write_error:
            raise self.write_error
        return dict(RESULT, manifest_sha256=sealed)


class MainTests(Base):
    """`main` with fakes for git and the media, and the real Media for the end-to-end cases."""

    def setUp(self):
        super().setUp()
        self.cfg = {"gitlab_url": URL, "ca_file": "/x/ca.pem", "bundle": {"root": "/odd/bundles", "min_free_mb": 1}}
        self.log, self.gits, self.made = [], [], []
        self.record = json.dumps({"state": "sealed", "bundle": BUNDLE, "manifest_sha256": "b" * 64})
        self.work_seen = []

    def deps(self, media=None, git=None, real_media=False):
        git = git or {}

        def make_git(token, cafile, workdir, user):
            self.work_seen.append(workdir)
            fake = LedgerGit(token=token, user=user, workdir=workdir, record=self.record, **git)
            fake.cafile = cafile
            self.gits.append(fake)
            return fake

        def make_media(staging, mount, say=None):
            self.made.append((staging, mount))
            if real_media:
                return self.media(say=say)
            return FakeMedia(self.log, say=say, **(media or {}))
        return wm.Deps(git=make_git, media=make_media, clock=lambda: NOW)

    def run_main(self, env=None, cfg=None, **kw):
        out = io.StringIO()
        env = dict(ENV) if env is None else env
        with mock.patch.object(wm.propose_locks, "load_config", return_value=cfg or self.cfg), \
                contextlib.redirect_stdout(out):
            code = wm.main([], env, self.deps(**kw))
        return code, out.getvalue()

    def pushes(self):
        return [c for g in self.gits for c in g.kinds("push")]

    def test_main_prints_next_command(self):
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        lines = out.splitlines()
        self.assertEqual(lines[-2], "MEDIA OK %s %s" % (BUNDLE, "b" * 64))
        self.assertEqual(lines[-1], "NEXT: Move-TransferMedia.ps1 -Media m2 -To tgta-import01")
        self.assertEqual(self.pushes(), [("push", "transfers", LedgerGit.TIP)])
        self.assertFalse([l for l in lines if l.startswith("ERROR")])

    def test_main_checks_before_it_writes(self):
        self.run_main()
        self.assertEqual([entry[0] for entry in self.log], ["check", "write"])
        self.assertEqual(self.log[0][1:], (BUNDLE, "b" * 64))
        self.assertEqual(self.log[1][2:], ([("a" * 64, "one")], "b" * 64))

    def test_main_uses_the_right_token_and_user_for_each_git(self):
        self.run_main()
        by_user = {g.user: g.token for g in self.gits}
        self.assertEqual(by_user, {"gitlab-ci-token": "jobtoken-456", "media-bot": "mediatoken-123"})
        self.assertEqual({g.cafile for g in self.gits}, {"/x/ca.pem"})
        urls = {c[1] for g in self.gits for c in g.kinds("clone")}
        self.assertEqual(urls, {URL + "/supply-chain/release.git"})
        self.assertEqual({c[2] for g in self.gits for c in g.kinds("clone")}, {"builds", "transfers"})

    def test_main_pushes_the_record_it_built(self):
        self.run_main()
        media_git = [g for g in self.gits if g.user == "media-bot"][0]
        commit = media_git.commits[0]
        self.assertEqual(list(commit["files"]), ["transfers/%s/20261203T150405Z.json" % BUNDLE])
        body = json.loads(list(commit["files"].values())[0])
        self.assertEqual(body["operator"], "joe")
        self.assertEqual(body["job"], "42")
        self.assertEqual(body["manifest_sha256"], "b" * 64)

    def test_main_removes_its_work_folder(self):
        self.run_main()
        self.assertTrue(self.work_seen)
        for folder in set(self.work_seen):
            self.assertFalse(os.path.exists(folder))

    def test_no_push_after_failure(self):
        for error in (wm.WriteError("WRITE_FAILED", "disk fault"), wm.WriteError("MEDIA_CHECK", "differs")):
            self.gits.clear()
            code, out = self.run_main(media={"write_error": error})
            self.assertEqual(code, 1)
            self.assertEqual(self.pushes(), [])
            self.assertEqual([g.kinds("clone") for g in self.gits if g.user == "media-bot"], [[]])
            self.assertIn("ERROR %s: " % error.code, out)
            self.assertNotIn("NEXT:", out)
            self.assertNotIn("MEDIA OK", out)
            self.assertNotIn("Do not move the media", out)  # nothing is on the media

    def test_a_refused_check_stops_before_the_write(self):
        code, out = self.run_main(media={"check_error": wm.WriteError("MEDIA_NOT_EMPTY", "the media already holds 'x'")})
        self.assertEqual(code, 1)
        self.assertEqual([entry[0] for entry in self.log], ["check"])
        self.assertIn("ERROR MEDIA_NOT_EMPTY: the media already holds 'x'", out)
        self.assertEqual(self.pushes(), [])

    def test_every_code_is_printed_with_exit_1(self):
        for code in wm.CODES:
            self.log.clear()
            exit_code, out = self.run_main(media={"check_error": wm.WriteError(code, "why")})
            self.assertEqual(exit_code, 1, code)
            self.assertIn("ERROR %s: why" % code, out)
        for code in wm.CODES:
            exit_code, out = self.run_main(media={"write_error": wm.WriteError(code, "why")})
            self.assertEqual(exit_code, 1, code)
            self.assertIn("ERROR %s: why" % code, out)

    def test_not_sealed_stops_before_the_media_is_touched(self):
        for record in ('{"state": "building", "bundle": "%s"}' % BUNDLE, "not json",
                       gitops.NoSuchPath("builds/x.json is not at HEAD")):
            self.record = record
            self.log.clear()
            self.made.clear()
            code, out = self.run_main()
            self.assertEqual(code, 1)
            self.assertIn("ERROR NOT_SEALED", out)
            self.assertEqual(self.log, [])
            self.assertEqual(self.made, [])

    def test_failed_push_after_good_write_says_so(self):
        code, out = self.run_main(git={"refuse": -1})
        self.assertEqual(code, 1)
        self.assertEqual([entry[0] for entry in self.log], ["check", "write"])
        self.assertIn("ERROR PUSH_FAILED", out)
        self.assertIn(wm.R5_TEXT, out)
        self.assertIn("Do not move the media. Tell Joe.", wm.R5_TEXT)
        self.assertIn("The bundle is on the media and checked. The record was not pushed.", wm.R5_TEXT)
        self.assertNotIn("NEXT:", out)

    def test_a_failure_after_the_rename_prints_the_same_text_and_does_not_push(self):
        # The message here holds none of R5's words: main reads the field, not the text.
        error = wm.WriteError("WRITE_FAILED", "fsync failed", on_media=True)
        code, out = self.run_main(media={"write_error": error})
        self.assertEqual(code, 1)
        self.assertIn("ERROR WRITE_FAILED: fsync failed", out)
        self.assertIn(wm.R5_TEXT, out)
        self.assertEqual(self.pushes(), [])
        self.assertEqual([g.kinds("clone") for g in self.gits if g.user == "media-bot"], [[]])
        self.assertNotIn("NEXT:", out)

    def test_the_text_of_a_message_does_not_trigger_r5(self):
        error = wm.WriteError("WRITE_FAILED", "Do not move the media. Tell Joe. (a hostile name)")
        code, out = self.run_main(media={"write_error": error})
        self.assertEqual(code, 1)
        self.assertNotIn(wm.R5_TEXT, out)

    def test_token_never_printed(self):
        tokens = (ENV["MEDIA_BOT_TOKEN"], ENV["CI_JOB_TOKEN"])
        both = "failed for %s and %s ok" % tokens

        def clean(out):
            self.assertIn("***", out)
            for token in tokens:
                self.assertNotIn(token, out)
        # Success: a line from the media code holds both tokens.
        code, out = self.run_main(media={"leak": both})
        self.assertEqual(code, 0)
        clean(out)
        # Failure while reading the record: a git fault holds both tokens.
        code, out = self.run_main(git={"clone_error": gitops.GitError(both), "clone_error_user": "gitlab-ci-token"})
        self.assertEqual(code, 1)
        self.assertIn("ERROR NOT_SEALED", out)
        clean(out)
        # Failure while pushing the record.
        code, out = self.run_main(git={"clone_error": gitops.GitError(both), "clone_error_user": "media-bot"})
        self.assertEqual(code, 1)
        self.assertIn("ERROR PUSH_FAILED", out)
        clean(out)
        # A media failure message that holds the tokens.
        code, out = self.run_main(media={"write_error": wm.WriteError("WRITE_FAILED", both)})
        self.assertEqual(code, 1)
        clean(out)

    def test_main_refuses_a_changed_server_url(self):
        code, out = self.run_main(env=dict(ENV, CI_SERVER_URL="https://evil.example"))
        self.assertEqual(code, 1)
        self.assertIn("ERROR BAD_INPUT", out)
        self.assertEqual((self.gits, self.made, self.log), ([], [], []))
        self.assertEqual(self.work_seen, [])

    def test_a_trailing_slash_on_the_server_url_is_the_same_address(self):
        code, out = self.run_main(env=dict(ENV, CI_SERVER_URL=URL + "/"))
        self.assertEqual(code, 0, out)

    def test_main_reads_no_endpoint_from_env(self):
        env = dict(ENV, RELEASE_URL="https://evil.example/release.git", BUNDLE_STAGING="/odd/staging",
                   MEDIA_MOUNT="/odd/media", BUNDLE_ROOT="/odd/root", CA_FILE="/odd/ca")
        code, out = self.run_main(env=env)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.made, [("/odd/bundles", "/media/transfer")])
        self.assertEqual({c[1] for g in self.gits for c in g.kinds("clone")}, {URL + "/supply-chain/release.git"})
        self.assertEqual({g.cafile for g in self.gits}, {"/x/ca.pem"})
        self.assertNotIn("evil.example", out)

    def test_bad_input_cases(self):
        cases = {
            "no media token": {k: v for k, v in ENV.items() if k != "MEDIA_BOT_TOKEN"},
            "empty media token": dict(ENV, MEDIA_BOT_TOKEN=""),
            "no job token": {k: v for k, v in ENV.items() if k != "CI_JOB_TOKEN"},
            "no server url": {k: v for k, v in ENV.items() if k != "CI_SERVER_URL"},
            "no project path": {k: v for k, v in ENV.items() if k != "CI_PROJECT_PATH"},
            "project path with dots": dict(ENV, CI_PROJECT_PATH="a/../b"),
            "project path with a space": dict(ENV, CI_PROJECT_PATH="a/b c"),
            "project path with no group": dict(ENV, CI_PROJECT_PATH="release"),
        }
        for name, env in cases.items():
            self.gits.clear()
            code, out = self.run_main(env=env)
            self.assertEqual(code, 1, name)
            self.assertIn("ERROR BAD_INPUT", out, name)
            self.assertEqual((self.gits, self.made, self.log), ([], [], []), name)

    def test_a_bad_bot_json_is_bad_input(self):
        out = io.StringIO()
        with mock.patch.object(wm.propose_locks, "load_config",
                               side_effect=propose_locks._BadConfig("bot.json is missing")), \
                contextlib.redirect_stdout(out):
            code = wm.main([], dict(ENV), self.deps())
        self.assertEqual(code, 1)
        self.assertIn("ERROR BAD_INPUT: bot.json is missing", out.getvalue())
        self.assertEqual((self.gits, self.made, self.log), ([], [], []))

    def test_a_bad_bundle_name_touches_nothing(self):
        for name in ("", "target-b-2026.12-1", "x\nINFO forged"):
            code, out = self.run_main(env=dict(ENV, BUNDLE=name))
            self.assertEqual(code, 1)
            self.assertIn("ERROR BAD_NAME", out)
            self.assertNotIn("\nINFO forged", out)
            self.assertEqual((self.gits, self.made, self.log), ([], [], []))
        env = {k: v for k, v in ENV.items() if k != "BUNDLE"}
        code, out = self.run_main(env=env)
        self.assertIn("ERROR BAD_NAME", out)

    def fail_the_ledgers_work_folder(self, error):
        """Patch mkdtemp so the ledger's folder (prefix transfers-) raises `error` and the others work."""
        real = tempfile.mkdtemp

        def mkdtemp(*a, **kw):
            if kw.get("prefix") == "transfers-":
                raise error
            return real(*a, **kw)
        return mock.patch("write_media.tempfile.mkdtemp", side_effect=mkdtemp)

    def test_a_work_folder_fault_after_a_good_write_is_push_failed_and_says_so(self):
        with self.fail_the_ledgers_work_folder(OSError(28, "No space left on device")):
            code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertEqual([entry[0] for entry in self.log], ["check", "write"])
        self.assertIn("ERROR PUSH_FAILED", out)
        self.assertIn(wm.R5_TEXT, out)
        self.assertEqual(self.pushes(), [])
        self.assertNotIn("NEXT:", out)

    def test_an_unexpected_fault_after_a_good_write_says_so_and_hides_its_text(self):
        tokens = (ENV["MEDIA_BOT_TOKEN"], ENV["CI_JOB_TOKEN"])
        for error in (RuntimeError("boom with %s and %s" % tokens), KeyError("odd"), ValueError("x\nINFO forged")):
            code, out = self.run_main(git={"error": error})
            self.assertEqual(code, 1, repr(error))
            self.assertEqual([entry[0] for entry in self.log][-2:], ["check", "write"])
            self.assertIn("ERROR PUSH_FAILED: unexpected %s" % type(error).__name__, out)
            self.assertIn(wm.R5_TEXT, out)
            self.assertNotIn("boom", out)  # the raw text is never printed
            self.assertNotIn("forged", out)
            for token in tokens:
                self.assertNotIn(token, out)
            self.assertNotIn("NEXT:", out)
            self.log.clear()

    def test_an_unexpected_fault_before_any_write_is_not_hidden(self):
        class Boom(Exception):
            pass
        with self.assertRaises(Boom):
            self.run_main(media={"check_error": Boom("a bug")})
        self.assertEqual([entry[0] for entry in self.log], ["check"])

    def test_a_work_folder_fault_at_the_start_is_bad_input(self):
        with mock.patch("write_media.tempfile.mkdtemp", side_effect=OSError(28, "No space left on device")):
            code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("ERROR BAD_INPUT", out)
        self.assertEqual((self.gits, self.made, self.log), ([], [], []))

    def test_a_git_setup_fault_is_bad_input(self):
        for error in (gitops.GitError("not a usable user name"), OSError(13, "Permission denied")):
            out = io.StringIO()

            def make_git(token, cafile, workdir, user, error=error):
                raise error
            deps = wm.Deps(git=make_git, media=lambda *a, **kw: self.fail("media made"), clock=lambda: NOW)
            with mock.patch.object(wm.propose_locks, "load_config", return_value=self.cfg), \
                    contextlib.redirect_stdout(out):
                code = wm.main([], dict(ENV), deps)
            self.assertEqual(code, 1)
            self.assertIn("ERROR BAD_INPUT", out.getvalue())

    # ---- With the real Media ----

    def sealed_record(self):
        self.record = json.dumps({"state": "sealed", "bundle": BUNDLE, "manifest_sha256": self.sealed})

    def test_end_to_end_with_the_real_media(self):
        self.sealed_record()
        code, out = self.run_main(real_media=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(os.listdir(self.mount)), ["MEDIA-ID", BUNDLE])
        self.assertIn("MEDIA OK %s %s" % (BUNDLE, self.sealed), out)
        self.assertEqual(len(self.pushes()), 1)

    def test_main_runs_the_real_check_before_the_write(self):
        self.sealed_record()
        _put(os.path.join(self.mount, "old.bin"), b"x")  # the media is not empty
        code, out = self.run_main(real_media=True)
        self.assertEqual(code, 1)
        self.assertIn("ERROR MEDIA_NOT_EMPTY", out)
        self.assertEqual(sorted(os.listdir(self.mount)), ["MEDIA-ID", "old.bin"])
        self.assertEqual(self.pushes(), [])

    def test_main_an_oserror_from_the_media_side_is_no_media(self):
        self.sealed_record()
        self.usage.side_effect = OSError(5, "Input/output error")
        code, out = self.run_main(real_media=True)
        self.assertEqual(code, 1)
        self.assertIn("ERROR NO_MEDIA", out)
        self.assertEqual(sorted(os.listdir(self.mount)), ["MEDIA-ID"])
        self.assertEqual(self.pushes(), [])

    def test_main_an_oserror_from_the_staging_walk_is_staging_differs(self):
        self.sealed_record()
        with self.staging_walk_fails():
            code, out = self.run_main(real_media=True)
        self.assertEqual(code, 1)
        self.assertIn("ERROR STAGING_DIFFERS", out)
        self.assertEqual(self.pushes(), [])

    def test_main_a_media_that_detached_after_the_check_writes_nothing(self):
        self.sealed_record()
        real = wm.Media.check

        def check_then_detach(media, bundle, sealed):
            rows = real(media, bundle, sealed)
            self.set_mountinfo()
            return rows
        with mock.patch.object(wm.Media, "check", check_then_detach):
            code, out = self.run_main(real_media=True)
        self.assertEqual(code, 1)
        self.assertIn("ERROR NO_MEDIA", out)
        self.assertEqual(sorted(os.listdir(self.mount)), ["MEDIA-ID"])
        self.assertEqual(self.pushes(), [])


if __name__ == "__main__":
    unittest.main()
