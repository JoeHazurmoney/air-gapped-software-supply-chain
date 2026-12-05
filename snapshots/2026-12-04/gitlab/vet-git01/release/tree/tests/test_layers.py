"""Tests for bin/layers.py (story P1-F6-S2).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

The OCI archives are built in setUp with tarfile and not committed. The zstd test and the rpm tests use
the real `zstd` and `rpm` of the release-tools image.
"""
import gzip
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import layers  # noqa: E402

PREFIX = "usr/lib/sysimage/rpm"
RELEASE_RPM = os.path.join(HERE, "fixtures", "bundle", "almalinux-release-10.3-1.noarch.rpm")


def sha(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def add_blob(tar, data):
    info = tarfile.TarInfo("blobs/sha256/" + sha(data)[7:])
    info.size = len(data)
    tar.addfile(info, io.BytesIO(data))
    return sha(data)


def layer_tar(members):
    """An uncompressed layer. A member is (name, data) for a file, (name, None) for a directory,
    (name, ("dir", mode)) for a directory with a mode, (name, ("sym", target)) or (name, ("hard", target))."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name, what in members:
            info = tarfile.TarInfo(name)
            if what is None:
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                tar.addfile(info)
            elif isinstance(what, tuple) and what[0] == "dir":
                info.type = tarfile.DIRTYPE
                info.mode = what[1]
                tar.addfile(info)
            elif isinstance(what, tuple):
                info.type = tarfile.SYMTYPE if what[0] == "sym" else tarfile.LNKTYPE
                info.linkname = what[1]
                tar.addfile(info)
            else:
                info.size = len(what)
                info.mode = 0o644
                tar.addfile(info, io.BytesIO(what))
    return buf.getvalue()


def zstd(data):
    return subprocess.run(["zstd", "-q", "-c"], input=data, capture_output=True, check=True).stdout


def compress(data, how):
    if how == "gzip":
        return gzip.compress(data)
    if how == "zstd":
        return zstd(data)
    return data


def make_archive(path, layer_specs):
    """An OCI archive. Each layer spec is (members, compression) with compression plain, gzip or zstd."""
    config = json.dumps({"config": {}}).encode()
    with tarfile.open(path, "w") as tar:
        cfg = add_blob(tar, config)
        descs = []
        for members, how in layer_specs:
            blob = compress(layer_tar(members), how)
            descs.append({"mediaType": "application/vnd.oci.image.layer.v1.tar", "digest": add_blob(tar, blob),
                          "size": len(blob)})
        manifest = json.dumps({"schemaVersion": 2, "config": {"digest": cfg, "size": len(config)},
                               "layers": descs}).encode()
        mdigest = add_blob(tar, manifest)
        index = json.dumps({"schemaVersion": 2, "manifests": [{"digest": mdigest, "size": len(manifest)}]}).encode()
        info = tarfile.TarInfo("index.json")
        info.size = len(index)
        tar.addfile(info, io.BytesIO(index))


def run(argv, **kw):
    return subprocess.run(argv, **kw)


class LayersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.archive = os.path.join(self.tmp.name, "a.tar")
        self.base = os.path.join(self.tmp.name, "build")
        os.makedirs(self.base)
        self.root = os.path.join(self.base, "root")
        os.makedirs(self.root)

    def build(self, *layer_specs):
        make_archive(self.archive, layer_specs)

    def extract(self, prefix=PREFIX):
        return layers.extract_prefix(self.archive, prefix, self.root, run)

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def read(self, rel):
        with open(self.path(rel), "rb") as f:
            return f.read()

    def tree(self):
        found = []
        for d, dirs, files in os.walk(self.root):
            for n in dirs + files:
                found.append(os.path.relpath(os.path.join(d, n), self.root).replace(os.sep, "/"))
        return sorted(found)

    def refused(self, members, prefix=PREFIX):
        self.build((members, "plain"))
        with self.assertRaises(ValueError):
            self.extract(prefix)
        # Nothing was written beside the root, either.
        self.assertEqual(sorted(os.listdir(self.base)), ["root"])
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["a.tar", "build"])

    def test_extracts_only_prefix(self):
        self.build(([("./etc/os-release", b"x"), ("./usr/", None), ("./" + PREFIX + "/", None),
                     ("./" + PREFIX + "/rpmdb.sqlite", b"db"), (PREFIX + "/sub/a", b"a"),
                     ("usr/lib/sysimage/rpm-other/z", b"z"), ("usr/lib/sysimage/rpmx", b"x")], "plain"),
                   ([("var/log/x", b"y"), ("./" + PREFIX + "/extra", b"e")], "gzip"))
        count = self.extract()
        self.assertEqual(count, 3)
        self.assertEqual(self.read(PREFIX + "/rpmdb.sqlite"), b"db")
        self.assertEqual(self.read(PREFIX + "/sub/a"), b"a")
        self.assertEqual(self.read(PREFIX + "/extra"), b"e")
        self.assertFalse(os.path.exists(self.path("etc")))
        self.assertFalse(os.path.exists(self.path("var")))
        self.assertFalse(os.path.exists(self.path("usr/lib/sysimage/rpm-other")))
        self.assertFalse(os.path.exists(self.path("usr/lib/sysimage/rpmx")))

    def test_a_later_layer_overwrites_an_earlier_one(self):
        self.build(([(PREFIX + "/f", b"old")], "plain"), ([(PREFIX + "/f", b"new")], "gzip"))
        self.extract()
        self.assertEqual(self.read(PREFIX + "/f"), b"new")

    def test_whiteout_removes_file(self):
        self.build(([(PREFIX + "/keep", b"k"), (PREFIX + "/old", b"o")], "plain"),
                   ([(PREFIX + "/.wh.old", b"")], "gzip"))
        self.extract()
        self.assertEqual(self.read(PREFIX + "/keep"), b"k")
        self.assertFalse(os.path.lexists(self.path(PREFIX, "old")))
        self.assertFalse(os.path.lexists(self.path(PREFIX, ".wh.old")))

    def test_whiteout_removes_a_directory_and_an_ancestor(self):
        self.build(([(PREFIX + "/sub/a", b"a"), (PREFIX + "/top", b"t")], "plain"),
                   ([(PREFIX + "/.wh.sub", b"")], "plain"))
        self.extract()
        self.assertEqual(self.tree(), ["usr", "usr/lib", "usr/lib/sysimage", PREFIX, PREFIX + "/top"])
        self.build(([(PREFIX + "/top", b"t")], "plain"), ([("usr/lib/sysimage/.wh.rpm", b"")], "plain"))
        self.extract()
        self.assertFalse(os.path.exists(self.path(PREFIX)))

    def test_opaque_whiteout_clears_dir(self):
        self.build(([(PREFIX + "/sub/a", b"a"), (PREFIX + "/sub/b", b"b"), (PREFIX + "/other", b"o")], "plain"),
                   ([(PREFIX + "/sub/.wh..wh..opq", b""), (PREFIX + "/sub/c", b"c")], "gzip"))
        self.extract()
        self.assertEqual(self.read(PREFIX + "/sub/c"), b"c")
        self.assertEqual(os.listdir(self.path(PREFIX, "sub")), ["c"])
        self.assertEqual(self.read(PREFIX + "/other"), b"o")

    def test_opaque_whiteout_keeps_files_its_own_layer_wrote_earlier(self):
        # The marker may come after the layer's own files in the tar. Only lower layers are cleared.
        self.build(([(PREFIX + "/sub/a", b"a")], "plain"),
                   ([(PREFIX + "/sub/c", b"c"), (PREFIX + "/sub/.wh..wh..opq", b"")], "plain"))
        self.extract()
        self.assertEqual(os.listdir(self.path(PREFIX, "sub")), ["c"])

    def test_opaque_whiteout_above_the_prefix(self):
        self.build(([(PREFIX + "/a", b"a")], "plain"),
                   ([("usr/lib/sysimage/.wh..wh..opq", b""), ("usr/lib/sysimage/rpm/b", b"b")], "plain"))
        self.extract()
        self.assertEqual(os.listdir(self.path(PREFIX)), ["b"])

    def test_whiteout_outside_the_prefix_is_ignored(self):
        self.build(([(PREFIX + "/a", b"a")], "plain"), ([("etc/.wh.x", b""), ("usr/lib/other/.wh..wh..opq", b"")],
                                                       "plain"))
        self.assertEqual(self.extract(), 1)
        self.assertEqual(self.read(PREFIX + "/a"), b"a")

    def test_path_escape_refused(self):
        self.refused([("../evil", b"x")])

    def test_dotdot_inside_the_prefix_refused(self):
        self.refused([(PREFIX + "/../../../../evil", b"x")])

    def test_absolute_path_refused(self):
        self.refused([("/" + PREFIX + "/x", b"x")])

    def test_symlink_out_of_root_refused(self):
        self.refused([(PREFIX + "/l", ("sym", "../../../../../../etc/passwd"))])

    def test_absolute_symlink_refused(self):
        self.refused([(PREFIX + "/l", ("sym", "/etc/passwd"))])

    def test_hard_link_out_of_root_refused(self):
        self.refused([(PREFIX + "/l", ("hard", "../../../../../../etc/passwd"))])

    def test_a_symlink_judged_by_where_it_really_sits(self):
        # "a" is a link to the root itself. "a/l" looks like it is inside, but "../x" from there is outside.
        self.refused([(PREFIX + "/a", ("sym", "../../../..")), (PREFIX + "/a/l", ("sym", "../x"))])

    def test_a_link_chain_that_looks_inside_but_really_leaves_root_is_refused(self):
        # x reaches root/usr. y = "x/../.." looks like it stays inside when the ".." are only counted, but
        # really it is the folder holding the root. A directory member over y must not chmod that folder.
        os.chmod(self.base, 0o750)
        self.build(([(PREFIX + "/x", ("sym", "../../..")), (PREFIX + "/y", ("sym", "x/../..")),
                     (PREFIX + "/y", ("dir", 0o777))], "plain"))
        with self.assertRaises(ValueError):
            self.extract()
        self.assertEqual(os.stat(self.base).st_mode & 0o777, 0o750)

    def test_a_directory_member_replaces_a_link_at_that_path(self):
        self.build(([(PREFIX + "/sub", ("dir", 0o750)), (PREFIX + "/d", ("sym", "sub"))], "plain"),
                   ([(PREFIX + "/d", ("dir", 0o777)), (PREFIX + "/d/f", b"f")], "gzip"))
        self.extract()
        self.assertFalse(os.path.islink(self.path(PREFIX, "d")))
        self.assertTrue(os.path.isdir(self.path(PREFIX, "d")))
        self.assertEqual(self.read(PREFIX + "/d/f"), b"f")
        self.assertEqual(os.listdir(self.path(PREFIX, "sub")), [])
        self.assertEqual(os.stat(self.path(PREFIX, "sub")).st_mode & 0o777, 0o750)

    def test_a_whiteout_named_dotdot_never_removes_the_folder_holding_the_root(self):
        # The prefix is a link to the root, and `.wh...` names `..` inside it: the folder holding the root.
        sentinel = os.path.join(self.base, "sentinel")
        with open(sentinel, "wb") as f:
            f.write(b"keep")
        self.build(([(PREFIX, ("sym", "../../.."))], "plain"), ([(PREFIX + "/.wh...", b"")], "plain"))
        with self.assertRaises(ValueError):
            self.extract()
        self.assertTrue(os.path.exists(sentinel))
        self.assertTrue(os.path.isdir(self.root))

    def test_a_whiteout_with_an_empty_or_dot_name_is_refused(self):
        for name in (".wh.", ".wh..", ".wh..."):
            for folder in (PREFIX, "usr/lib", ""):
                with self.subTest(name=name, folder=folder):
                    member = (folder + "/" if folder else "") + name
                    self.build(([(PREFIX + "/keep", b"k")], "plain"), ([(member, b"")], "plain"))
                    with self.assertRaises(ValueError):
                        self.extract()
                    self.assertEqual(self.read(PREFIX + "/keep"), b"k")

    def test_links_inside_root_are_kept(self):
        self.build(([(PREFIX + "/db", b"data"), (PREFIX + "/sym", ("sym", "db")),
                     (PREFIX + "/hard", ("hard", "./" + PREFIX + "/db")),
                     (PREFIX + "/up", ("sym", "../../../../usr/lib/sysimage/rpm/db"))], "plain"))
        self.assertEqual(self.extract(), 4)
        self.assertTrue(os.path.islink(self.path(PREFIX, "sym")))
        self.assertEqual(self.read(PREFIX + "/sym"), b"data")
        self.assertEqual(self.read(PREFIX + "/hard"), b"data")
        self.assertFalse(os.path.islink(self.path(PREFIX, "hard")))
        self.assertEqual(self.read(PREFIX + "/up"), b"data")

    def test_hard_link_to_a_file_that_was_not_extracted_refused(self):
        self.refused([(PREFIX + "/h", ("hard", "etc/os-release"))])

    # --- the ostree-container layout of a bootc image (#154) ---
    # Every file under usr/ is a hard link to an object under sysroot/ostree/repo/objects, earlier in the same
    # layer. An object may itself be a symlink. rpm then reads the database through usr/lib/sysimage/rpm.

    OSTREE_DB = "sysroot/ostree/repo/objects/17/aa.file"
    OSTREE_LINK = "sysroot/ostree/repo/objects/53/bb.file"

    def ostree_members(self):
        return [(self.OSTREE_DB, b"DB"),
                ("usr/share/rpm/rpmdb.sqlite", ("hard", self.OSTREE_DB)),
                (self.OSTREE_LINK, ("sym", "../../share/rpm")),
                (PREFIX, ("hard", self.OSTREE_LINK))]

    def check_ostree_root(self):
        self.assertTrue(os.path.islink(self.path(PREFIX)))
        self.assertEqual(os.readlink(self.path(PREFIX)), "../../share/rpm")
        self.assertEqual(self.read("usr/share/rpm/rpmdb.sqlite"), b"DB")
        self.assertFalse(os.path.lexists(self.path("sysroot")))
        self.assertEqual(sorted(os.listdir(self.base)), ["root"])

    def test_ostree_layout_rpmdb_is_read(self):
        self.build(([("usr/share/rpm", None)], "plain"), (self.ostree_members(), "gzip"))
        self.assertEqual(self.extract(PREFIX + "/"), 2)
        self.check_ostree_root()

    def test_ostree_layout_rpmdb_is_read_from_a_zstd_layer(self):
        self.build(([("usr/share/rpm", None)], "plain"), (self.ostree_members(), "zstd"))
        self.assertEqual(self.extract(PREFIX + "/"), 2)
        self.check_ostree_root()

    def test_a_hard_link_to_a_regular_object_outside_the_prefix_is_copied(self):
        self.build(([("sysroot/obj/x.file", b"X"), (PREFIX + "/db", ("hard", "sysroot/obj/x.file"))], "plain"))
        self.assertEqual(self.extract(), 1)
        self.assertEqual(self.read(PREFIX + "/db"), b"X")
        self.assertFalse(os.path.islink(self.path(PREFIX, "db")))
        self.assertFalse(os.path.lexists(self.path("sysroot")))
        self.assertEqual(sorted(os.listdir(self.base)), ["root"])

    def test_a_hard_link_to_a_symlink_object_that_leaves_the_root_is_refused(self):
        for target in ("../../../../../etc", "/etc", "../../../../../../../../etc/passwd"):
            with self.subTest(target=target):
                self.refused([("sysroot/obj/s.file", ("sym", target)), (PREFIX + "/l", ("hard", "sysroot/obj/s.file"))])

    def test_a_hard_link_to_something_that_is_not_a_file_or_symlink_is_refused(self):
        self.refused([("sysroot/obj/d", None), (PREFIX + "/l", ("hard", "sysroot/obj/d"))])

    def test_a_hard_link_to_a_source_missing_from_its_own_layer_is_refused(self):
        self.build(([("sysroot/obj/x.file", b"X")], "plain"),
                   ([(PREFIX + "/l", ("hard", "sysroot/obj/x.file"))], "gzip"))
        with self.assertRaisesRegex(ValueError, "not a file that was extracted"):
            self.extract()
        self.assertEqual(sorted(os.listdir(self.base)), ["root"])
        self.build(([("sysroot/obj/x.file", b"X")], "plain"), ([(PREFIX + "/l", ("hard", "sysroot/other"))], "gzip"))
        with self.assertRaisesRegex(ValueError, "not a file that was extracted"):
            self.extract()
        self.assertEqual(sorted(os.listdir(self.base)), ["root"])
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["a.tar", "build"])

    def test_a_prefix_chain_of_four_links_is_followed(self):
        members = [("a", ("sym", "b")), ("b", ("sym", "c")), ("c", ("sym", "d")), ("d", ("sym", "e")),
                   ("e", None), ("e/f", b"F")]
        self.build((members, "gzip"))
        self.assertEqual(self.extract("a"), 5)
        self.assertEqual(self.read("a/f"), b"F")

    def test_a_prefix_chain_of_more_than_four_links_is_refused(self):
        members = [("a", ("sym", "b")), ("b", ("sym", "c")), ("c", ("sym", "d")), ("d", ("sym", "e")),
                   ("e", ("sym", "f")), ("f", None)]
        self.build((members, "plain"))
        with self.assertRaisesRegex(ValueError, "chain of more than 4 links"):
            self.extract("a")

    def test_prefix_links_that_loop_are_refused(self):
        self.build(([("a", ("sym", "b")), ("b", ("sym", "a"))], "plain"))
        with self.assertRaisesRegex(ValueError, "chain of more than 4 links"):
            self.extract("a")

    def test_a_prefix_link_that_ends_outside_the_root_is_refused(self):
        # `a` points at d/x. The second layer's zstd step runs after `a` is made, and a link to outside the
        # root appears at d, as a hostile layer set could not do through this module but a root left over could.
        self.build(([("a", ("sym", "d/x"))], "plain"), ([("noise", b"n")], "zstd"))
        outside = os.path.join(self.tmp.name, "outside")
        os.makedirs(outside)

        def sneaky(argv, **kw):
            os.symlink(outside, os.path.join(self.root, "d"))
            return subprocess.run(argv, **kw)

        with self.assertRaisesRegex(ValueError, "outside the root"):
            layers.extract_prefix(self.archive, "a", self.root, sneaky)

    def test_a_whiteout_in_a_later_layer_still_removes_the_file_after_following_the_prefix(self):
        self.build(([("usr/share/rpm", None)], "plain"), (self.ostree_members(), "gzip"),
                   ([("usr/share/rpm/.wh.rpmdb.sqlite", b"")], "gzip"))
        self.extract(PREFIX + "/")
        self.assertTrue(os.path.islink(self.path(PREFIX)))
        self.assertFalse(os.path.lexists(self.path("usr/share/rpm/rpmdb.sqlite")))
        self.assertTrue(os.path.isdir(self.path("usr/share/rpm")))
        self.assertEqual(sorted(os.listdir(self.base)), ["root"])

    # A following round (prefix usr/share/rpm) must not undo what round 1 (prefix usr/lib/sysimage/rpm) did.
    # A whiteout only ever removes things inside the current prefix. At a parent of the prefix it removes the
    # prefix, unless the layer wrote it (a plain whiteout) or wrote under the child on the way to it (opaque).

    def test_an_opaque_whiteout_above_the_prefix_spares_the_link_its_own_layer_wrote(self):
        for before in (False, True):
            with self.subTest(marker_before_the_link=before):
                members = self.ostree_members()
                marker = ("usr/.wh..wh..opq", b"")
                members = [marker] + members if before else members + [marker]
                self.build(([("usr/share/rpm", None)], "plain"), (members, "gzip"))
                self.assertEqual(self.extract(PREFIX + "/"), 2)
                self.check_ostree_root()

    def test_an_opaque_whiteout_above_the_prefix_in_a_later_layer_removes_everything(self):
        # Expected: the link and usr/share/rpm are both gone. The later layer wrote nothing under usr/lib, so
        # its opaque whiteout at usr empties usr of what lower layers put there, and the link was one of them.
        # With no link left there is nothing to follow, so no database is unpacked and the count is 0.
        self.build(([("usr/share/rpm", None)], "plain"), (self.ostree_members(), "gzip"),
                   ([("usr/.wh..wh..opq", b""), ("usr/other", b"o")], "gzip"))
        self.assertEqual(self.extract(PREFIX + "/"), 0)
        self.assertFalse(os.path.lexists(self.path(PREFIX)))
        self.assertFalse(os.path.lexists(self.path("usr/share/rpm")))

    def test_a_whiteout_of_a_parent_of_the_followed_folder_keeps_the_link(self):
        # Expected: extract_prefix returns, and the link is left dangling. `.wh.share` is a parent of the
        # followed folder usr/share/rpm but not of the first prefix, so round 1 ignores it and round 2 removes
        # usr/share/rpm. The link still resolves inside the root, so final_check accepts it. That is what the
        # image really holds, and baseline_package_count then refuses it as an empty database.
        self.build(([("usr/share/rpm", None)], "plain"), (self.ostree_members(), "gzip"),
                   ([("usr/.wh.share", b"")], "gzip"))
        self.assertEqual(self.extract(PREFIX + "/"), 1)
        self.assertTrue(os.path.islink(self.path(PREFIX)))
        self.assertFalse(os.path.exists(self.path(PREFIX)))
        self.assertFalse(os.path.lexists(self.path("usr/share/rpm")))

    def test_a_whiteout_of_usr_in_a_later_layer_removes_the_link_in_round_one(self):
        # Expected: extract_prefix returns 0. `.wh.usr` names a parent of the first prefix, so round 1 removes
        # the link, as it would on the image. There is then no link to follow.
        self.build(([("usr/share/rpm", None)], "plain"), (self.ostree_members(), "gzip"), ([(".wh.usr", b"")], "gzip"))
        self.assertEqual(self.extract(PREFIX + "/"), 0)
        self.assertFalse(os.path.lexists(self.path(PREFIX)))

    def test_a_whiteout_of_a_parent_in_the_layer_that_wrote_the_prefix_spares_it(self):
        self.build(([(PREFIX + "/old", b"o")], "plain"), ([(PREFIX + "/new", b"n"), (".wh.usr", b"")], "plain"))
        self.extract()
        self.assertEqual(self.read(PREFIX + "/new"), b"n")

    def test_zstd_layer_read(self):
        self.build(([(PREFIX + "/a", b"plain")], "plain"), ([(PREFIX + "/b", b"zst")], "zstd"),
                   ([(PREFIX + "/.wh.a", b""), ("./" + PREFIX + "/c", b"gz")], "gzip"))
        self.assertEqual(self.extract(), 2)
        self.assertEqual(self.read(PREFIX + "/b"), b"zst")
        self.assertEqual(self.read(PREFIX + "/c"), b"gz")
        self.assertFalse(os.path.exists(self.path(PREFIX, "a")))
        # The decompressed layer was a temp file; none is left next to the root.
        self.assertEqual(sorted(os.listdir(self.base)), ["root"])

    def test_zstd_goes_through_the_injected_run(self):
        self.build(([(PREFIX + "/b", b"zst")], "zstd"))
        calls = []

        def fake(argv, **kw):
            calls.append(argv)
            return subprocess.run(argv, **kw)

        layers.extract_prefix(self.archive, PREFIX, self.root, fake)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][:3], ["zstd", "-dc", "-o"])

    def test_zstd_failure_is_an_error(self):
        self.build(([(PREFIX + "/b", b"zst")], "zstd"))
        with self.assertRaises(ValueError):
            layers.extract_prefix(self.archive, PREFIX, self.root,
                                  lambda argv, **kw: subprocess.CompletedProcess(argv, 1, b"", b"bad"))
        self.assertEqual(sorted(os.listdir(self.base)), ["root"])

    def test_a_bad_archive_is_an_error(self):
        with open(self.archive, "wb") as f:
            f.write(b"not a tar")
        with self.assertRaises(ValueError):
            self.extract()

    def test_empty_rpmdb_is_an_error(self):
        os.makedirs(os.path.join(self.root, "usr/lib/sysimage/rpm"))
        subprocess.run(["rpm", "--root", self.root, "--initdb"], check=True, capture_output=True)
        with self.assertRaises(ValueError):
            layers.baseline_package_count(self.root, run)

    def test_a_root_without_a_database_is_an_error(self):
        with self.assertRaises(ValueError):
            layers.baseline_package_count(os.path.join(self.tmp.name, "nowhere"), run)

    def install_release(self):
        subprocess.run(["rpm", "--root", self.root, "-i", "--justdb", "--nodeps", RELEASE_RPM],
                       check=True, capture_output=True)

    def test_releasever_read_from_root(self):
        self.install_release()
        self.assertEqual(layers.baseline_releasever(self.root, run), "10.3")
        self.assertEqual(layers.baseline_package_count(self.root, run), 1)

    def test_releasever_is_an_error_when_the_package_is_missing(self):
        os.makedirs(os.path.join(self.root, "usr/lib/sysimage/rpm"))
        subprocess.run(["rpm", "--root", self.root, "--initdb"], check=True, capture_output=True)
        with self.assertRaises(ValueError):
            layers.baseline_releasever(self.root, run)

    def test_a_database_read_out_of_an_archive_works(self):
        # The same database, carried in a layer, is readable after extract_prefix.
        self.install_release()
        members = []
        top = self.path(PREFIX)
        for d, dirs, files in os.walk(top):
            rel = os.path.relpath(d, self.root).replace(os.sep, "/")
            members.append((rel, None))
            for n in files:
                with open(os.path.join(d, n), "rb") as f:
                    members.append((rel + "/" + n, f.read()))
        other = os.path.join(self.tmp.name, "other")
        os.makedirs(other)
        self.build((members, "zstd"))
        self.root = other
        self.assertGreater(self.extract(), 0)
        self.assertEqual(layers.baseline_package_count(other, run), 1)
        self.assertEqual(layers.baseline_releasever(other, run), "10.3")


if __name__ == "__main__":
    unittest.main()
