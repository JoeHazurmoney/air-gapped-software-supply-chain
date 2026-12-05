"""Tests for baseline_rpmdb.extract (story P1-F1-S10, #203). No network and no podman: the skopeo copy
is patched to write a dir: layout built with tarfile.
Run: python -m unittest discover -s catalog/tools/tests"""
import contextlib
import gzip
import hashlib
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "sizing"))
import baseline_rpmdb  # noqa: E402

OSTREE_DB = "usr/lib/sysimage/rpm-ostree-base-db/rpmdb.sqlite"
SHARE_DB = "usr/share/rpm/rpmdb.sqlite"
SYSIMAGE_DB = "usr/lib/sysimage/rpm/rpmdb.sqlite"
OBJ = "sysroot/ostree/repo/objects/b9/99fce8.file"
DIGEST = "sha256:" + "6" * 64
REF = "quay.io/almalinuxorg/almalinux-bootc:10.3-20261121@" + DIGEST


def reg(name, data):
    return ("file", name, data)


def link(name, target):
    return ("link", name, target)


def wh(name):
    return ("file", name, b"")


def layer_bytes(entries):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for kind, name, payload in entries:
            ti = tarfile.TarInfo(name)
            if kind == "link":
                ti.type = tarfile.LNKTYPE
                ti.linkname = payload
                tf.addfile(ti)
            else:
                ti.size = len(payload)
                tf.addfile(ti, io.BytesIO(payload))
    return gzip.compress(buf.getvalue())


def write_layout(dest, layers):
    """A skopeo dir: layout: manifest.json plus one blob per layer, named by hex digest."""
    digests = []
    for entries in layers:
        blob = layer_bytes(entries)
        hexd = hashlib.sha256(blob).hexdigest()
        with open(os.path.join(dest, hexd), "wb") as f:
            f.write(blob)
        digests.append({"mediaType": "application/vnd.oci.image.layer.v1.tar+gzip",
                        "digest": "sha256:" + hexd, "size": len(blob)})
    with open(os.path.join(dest, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"schemaVersion": 2, "layers": digests}, f)


class Extract(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dest = os.path.join(self.tmp.name, "root1")
        self.copies = []

    def extract(self, layers):
        def fake_copy(src, dst):
            self.copies.append((src, dst))
            write_layout(dst, layers)
        with mock.patch.object(baseline_rpmdb, "skopeo_copy", fake_copy):
            return baseline_rpmdb.extract(REF, self.dest)

    def out(self, root):
        with open(os.path.join(root, SYSIMAGE_DB), "rb") as f:
            return f.read()

    def test_picks_newest_layer_with_rpmdb(self):
        root = self.extract([[reg(OSTREE_DB, b"old bytes")], [reg("etc/other", b"x")], [reg(OSTREE_DB, b"new bytes")]])
        self.assertEqual(root, self.dest)
        self.assertEqual(self.out(root), b"new bytes")

    def test_picks_newest_layer_at_the_final_path(self):
        # The path rpm reads itself, when an image has a plain database there.
        root = self.extract([[reg(SYSIMAGE_DB, b"one")], [reg(SYSIMAGE_DB, b"two")]])
        self.assertEqual(self.out(root), b"two")

    def test_whiteout_removes_rpmdb(self):
        layers = [[reg(OSTREE_DB, b"db")], [wh("usr/lib/sysimage/rpm-ostree-base-db/.wh.rpmdb.sqlite")]]
        with self.assertRaises(ValueError):
            self.extract(layers)

    def test_whiteout_of_the_parent_folder_removes_rpmdb(self):
        layers = [[reg(OSTREE_DB, b"db")], [wh("usr/lib/sysimage/.wh.rpm-ostree-base-db")]]
        with self.assertRaises(ValueError):
            self.extract(layers)

    def test_opaque_folder_removes_older_rpmdb(self):
        layers = [[reg(OSTREE_DB, b"db")], [wh("usr/lib/sysimage/rpm-ostree-base-db/.wh..wh..opq")]]
        with self.assertRaises(ValueError):
            self.extract(layers)

    def test_file_added_after_whiteout_survives(self):
        layers = [[reg(OSTREE_DB, b"old")], [wh("usr/lib/sysimage/rpm-ostree-base-db/.wh.rpmdb.sqlite")],
                  [reg(OSTREE_DB, b"back")]]
        self.assertEqual(self.out(self.extract(layers)), b"back")

    def test_whiteout_and_new_file_in_one_layer_keeps_the_new_file(self):
        layers = [[reg(OSTREE_DB, b"old")],
                  [reg(OSTREE_DB, b"new"), wh("usr/lib/sysimage/rpm-ostree-base-db/.wh..wh..opq")]]
        self.assertEqual(self.out(self.extract(layers)), b"new")

    def test_follows_hard_link(self):
        # As in the real bootc image: the db entry is a hard link to an ostree object.
        data = b"sqlite bytes " * 1000
        layers = [[reg(OBJ, data)], [reg("etc/x", b"y")], [link(OSTREE_DB, OBJ)]]
        root = self.extract(layers)
        self.assertEqual(self.out(root), data)

    def test_follows_hard_link_in_the_same_layer(self):
        data = b"same layer"
        root = self.extract([[reg(OBJ, data), link(OSTREE_DB, OBJ)]])
        self.assertEqual(self.out(root), data)

    def test_hard_link_target_missing_raises(self):
        with self.assertRaises(ValueError):
            self.extract([[link(OSTREE_DB, OBJ)]])

    def test_search_order_prefers_ostree_base_db(self):
        # The share db sits in a newer layer, but the ostree base db comes first in the search order.
        layers = [[reg(OSTREE_DB, b"ostree")], [reg(SHARE_DB, b"share")], [reg(SYSIMAGE_DB, b"sysimage")]]
        self.assertEqual(self.out(self.extract(layers)), b"ostree")

    def test_search_order_falls_back_to_share_then_sysimage(self):
        self.assertEqual(self.out(self.extract([[reg(SHARE_DB, b"share")], [reg(SYSIMAGE_DB, b"sysimage")]])), b"share")
        self.assertEqual(self.out(self.extract([[reg(SYSIMAGE_DB, b"sysimage")]])), b"sysimage")

    def test_no_rpmdb_anywhere_raises(self):
        with self.assertRaises(ValueError):
            self.extract([[reg("etc/os-release", b"x")]])

    def test_pulls_by_digest_without_the_tag_and_cleans_up(self):
        root = self.extract([[reg(OSTREE_DB, b"db")]])
        self.assertEqual(len(self.copies), 1)
        src, scratch = self.copies[0]
        self.assertEqual(src, "docker://quay.io/almalinuxorg/almalinux-bootc@" + DIGEST)
        self.assertFalse(os.path.exists(scratch))
        self.assertEqual(sorted(os.listdir(root)), ["usr"])

    def test_registry_with_a_port_keeps_its_port(self):
        self.assertEqual(baseline_rpmdb.pull_ref("10.77.0.10:5000/x/y@" + DIGEST), "10.77.0.10:5000/x/y@" + DIGEST)
        self.assertEqual(baseline_rpmdb.pull_ref("10.77.0.10:5000/x/y:1@" + DIGEST), "10.77.0.10:5000/x/y@" + DIGEST)

    def test_ref_without_digest_is_refused(self):
        with self.assertRaises(ValueError):
            baseline_rpmdb.extract("quay.io/x/y:1", self.dest)

    def test_layer_media_type_zstd_is_refused_clearly(self):
        def fake_copy(src, dst):
            with open(os.path.join(dst, "z" * 8), "wb") as f:
                f.write(b"\x28\xb5\x2f\xfd" + b"\0" * 20)
            with open(os.path.join(dst, "manifest.json"), "w", encoding="utf-8") as f:
                json.dump({"layers": [{"digest": "sha256:" + "z" * 8}]}, f)
        with mock.patch.object(baseline_rpmdb, "skopeo_copy", fake_copy), self.assertRaisesRegex(ValueError, "zstd"):
            baseline_rpmdb.extract(REF, self.dest)


class Cli(unittest.TestCase):
    def test_prints_roots_and_images_for_the_finisher(self):
        import yaml
        with tempfile.TemporaryDirectory() as d:
            cand = os.path.join(d, "candidates.yaml")
            refs = ["quay.io/x/y:1@sha256:" + "a" * 64, "quay.io/x/y:2@sha256:" + "b" * 64]
            with open(cand, "w", encoding="utf-8") as f:
                yaml.safe_dump({"baseline": {"images": refs}}, f)
            seen = []

            def fake_extract(ref, dest):
                seen.append((ref, dest))
                return dest
            out = io.StringIO()
            with mock.patch.object(baseline_rpmdb, "CANDIDATES", cand), \
                    mock.patch.object(baseline_rpmdb, "extract", fake_extract), contextlib.redirect_stdout(out):
                code = baseline_rpmdb.main([os.path.join(d, "out")])
            self.assertEqual(code, 0)
            root1, root2 = os.path.join(os.path.abspath(os.path.join(d, "out")), "root1"), \
                os.path.join(os.path.abspath(os.path.join(d, "out")), "root2")
            self.assertEqual(seen, [(refs[0], root1), (refs[1], root2)])
            lines = [ln for ln in out.getvalue().splitlines() if ln.startswith("SIZING_")]
            self.assertEqual(lines, [f"SIZING_BASELINE_ROOTS={root1} {root2}", f"SIZING_BASELINE_IMAGES={refs[0]} {refs[1]}"])

    def test_usage_without_dest(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(baseline_rpmdb.main([]), 2)


if __name__ == "__main__":
    unittest.main()
