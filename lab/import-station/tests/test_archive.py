import hashlib
import io
import os
import sys
import tarfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import archive  # noqa: E402
import fakes  # noqa: E402
import make_test_bundle as mtb  # noqa: E402


def write_tar(path, members):
    """Members are `(name, bytes)`, or `(name, TarInfo type, linkname)` for a link."""
    with tarfile.open(path, "w") as tar:
        for member in members:
            info = tarfile.TarInfo(member[0])
            if len(member) == 3:
                info.type, info.linkname = member[1], member[2]
                tar.addfile(info)
            else:
                info.size = len(member[1])
                tar.addfile(info, io.BytesIO(member[1]))


class FormTests(unittest.TestCase):
    def test_form_of_by_suffix(self):
        self.assertEqual(archive.form_of("/m/images/c/0123456789abcdef.oci-archive.tar"), "oci")
        self.assertEqual(archive.form_of("/m/images/c/0123456789abcdef.dir.tar"), "docker-v2")

    def test_form_of_refuses_other_names(self):
        for name in ("a.tar", "a.oci-archive.tar.gz", "a.dir", "oci-archive.tar.txt"):
            with self.assertRaises(ValueError, msg=name):
                archive.form_of(name)


class DigestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = fakes.temp_dir(self)

    def test_oci_digest_is_the_manifest_blob_digest(self):
        path = os.path.join(self.tmp, "a.oci-archive.tar")
        digest = mtb.write_image(path, "oci", "one")
        self.assertEqual(archive.archive_digest(path), digest)
        with tarfile.open(path) as tar:
            blob = tar.extractfile("blobs/sha256/" + digest[7:]).read()
        self.assertEqual(digest, "sha256:" + hashlib.sha256(blob).hexdigest())

    def test_oci_blob_that_does_not_hash_to_its_name_is_refused(self):
        path = os.path.join(self.tmp, "a.oci-archive.tar")
        digest = mtb.write_image(path, "oci", "one")
        with tarfile.open(path) as tar:
            members = [(m.name, tar.extractfile(m).read()) for m in tar.getmembers()]
        members = [(n, b"tampered" if n.endswith(digest[7:]) else d) for n, d in members]
        write_tar(path, members)
        with self.assertRaises(ValueError):
            archive.archive_digest(path)

    def test_oci_index_with_two_manifests_is_refused(self):
        path = os.path.join(self.tmp, "a.oci-archive.tar")
        write_tar(path, [("index.json", b'{"manifests":[{"digest":"sha256:' + b"0" * 64 + b'"},{"digest":"sha256:'
                                        + b"1" * 64 + b'"}]}')])
        with self.assertRaises(ValueError):
            archive.archive_digest(path)

    def test_not_a_tar_is_refused(self):
        path = os.path.join(self.tmp, "a.oci-archive.tar")
        with open(path, "wb") as fh:
            fh.write(b"not a tar file at all" * 100)
        with self.assertRaises(ValueError):
            archive.archive_digest(path)

    def test_dir_tar_digest_rule(self):
        path = os.path.join(self.tmp, "a.dir.tar")
        digest = mtb.write_image(path, "docker-v2", "two")
        with tarfile.open(path) as tar:
            manifest = tar.extractfile("manifest.json").read()
        self.assertEqual(archive.archive_digest(path), "sha256:" + hashlib.sha256(manifest).hexdigest())
        self.assertEqual(archive.archive_digest(path), digest)

    def test_dir_tar_without_manifest_is_refused(self):
        path = os.path.join(self.tmp, "a.dir.tar")
        write_tar(path, [("version", b"1")])
        with self.assertRaises(ValueError):
            archive.archive_digest(path)


class UnpackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = fakes.temp_dir(self)
        self.path = os.path.join(self.tmp, "a.dir.tar")
        self.dest = os.path.join(self.tmp, "out")

    def test_unpack_dir_writes_the_files(self):
        mtb.write_image(self.path, "docker-v2", "three")
        archive.unpack_dir(self.path, self.dest)
        self.assertTrue(os.path.isfile(os.path.join(self.dest, "manifest.json")))
        self.assertTrue(os.path.isfile(os.path.join(self.dest, "version")))

    def test_unpack_dir_keeps_folders_and_a_leading_dot_slash(self):
        write_tar(self.path, [("./sub/file", b"x")])
        archive.unpack_dir(self.path, self.dest)
        with open(os.path.join(self.dest, "sub", "file"), "rb") as fh:
            self.assertEqual(fh.read(), b"x")

    def test_unpack_dir_refuses_unsafe_members_and_writes_nothing(self):
        outside = os.path.join(self.tmp, "x")
        cases = {
            "dot dot": [("good", b"1"), ("../x", b"2")],
            "dot dot inside": [("a/../../x", b"2")],
            "absolute": [("good", b"1"), (outside, b"2")],
            "symlink": [("good", b"1"), ("link", tarfile.SYMTYPE, "/etc/passwd")],
            "hard link": [("good", b"1"), ("link", tarfile.LNKTYPE, "good")],
            "device": [("dev", tarfile.CHRTYPE, "")],
            "control character": [("a\nb", b"2")],
        }
        for label, members in cases.items():
            with self.subTest(label):
                write_tar(self.path, members)
                with self.assertRaises(ValueError):
                    archive.unpack_dir(self.path, self.dest)
                self.assertFalse(os.path.exists(self.dest))
                self.assertFalse(os.path.exists(outside))

    def test_unpack_dir_refuses_an_oci_archive(self):
        path = os.path.join(self.tmp, "a.oci-archive.tar")
        mtb.write_image(path, "oci", "four")
        with self.assertRaises(ValueError):
            archive.unpack_dir(path, self.dest)


if __name__ == "__main__":
    unittest.main()
