import collections
import hashlib
import json
import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fakes  # noqa: E402
import import_bundle as ib  # noqa: E402
import make_test_bundle as mtb  # noqa: E402

NAME = mtb.NAME
DIGEST = "sha256:" + "ab" * 32
USAGE = collections.namedtuple("usage", "total used free")


def read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


class VerifyCase(unittest.TestCase):
    def setUp(self):
        self.state = fakes.temp_dir(self)
        self.scratch = fakes.temp_dir(self)
        self.store = fakes.FakeStore()

    def make(self, **kwargs):
        self.media, self.bundle = fakes.media_root(self, **kwargs)
        return self.bundle

    def verify(self, store=None, **kwargs):
        return ib.verify(self.bundle, store or self.store, self.state, self.scratch, **kwargs)

    def refused(self, code, store=None, **kwargs):
        """Run verify, expect `code`, and check that the store saw no write. Return the error."""
        store = store or self.store
        with self.assertRaises(ib.BundleError) as ctx:
            self.verify(store, **kwargs)
        self.assertEqual(ctx.exception.code, code, str(ctx.exception))
        self.assertEqual(store.writes, [])
        self.assertLessEqual(len(ctx.exception.path), ib.LABEL_MAX)
        self.assertTrue(str(ctx.exception).isprintable(), repr(str(ctx.exception)))
        return ctx.exception

    def find_refused(self, code):
        with self.assertRaises(ib.BundleError) as ctx:
            ib.find_bundle(self.media)
        self.assertEqual(ctx.exception.code, code)

    def image(self, form):
        return next(i for i in self.verify().images if i.form == form)


class FindBundleTests(VerifyCase):
    def test_finds_the_one_bundle(self):
        self.make()
        self.assertEqual(ib.find_bundle(self.media), self.bundle)

    def test_no_bundle(self):
        self.make()
        shutil.rmtree(self.bundle)
        self.find_refused("NO_BUNDLE")

    def test_two_bundles_refused(self):
        self.make()
        shutil.copytree(self.bundle, os.path.join(self.media, "target-a-2000.01-2"))
        self.find_refused("MANY_BUNDLES")

    def test_partial_folder_refused(self):
        self.make()
        os.mkdir(os.path.join(self.media, NAME + ".partial"))
        self.find_refused("NO_BUNDLE")

    def test_partial_file_refused(self):
        self.make()
        with open(os.path.join(self.media, "x.partial"), "w") as fh:
            fh.write("x")
        self.find_refused("NO_BUNDLE")

    def test_wrong_media_id(self):
        self.make()
        with open(os.path.join(self.media, "MEDIA-ID"), "w") as fh:
            fh.write("m3\n")
        self.find_refused("NO_BUNDLE")

    def test_missing_media_id(self):
        self.make()
        os.remove(os.path.join(self.media, "MEDIA-ID"))
        self.find_refused("NO_BUNDLE")

    def test_other_folders_are_not_bundles(self):
        self.make()
        os.mkdir(os.path.join(self.media, "lost+found"))
        os.mkdir(os.path.join(self.media, "target-b-2000.01-1"))
        self.assertEqual(ib.find_bundle(self.media), self.bundle)

    def test_a_link_named_like_a_bundle_is_not_a_bundle(self):
        self.make()
        os.symlink(self.bundle, os.path.join(self.media, "target-a-2000.01-2"))
        self.assertEqual(ib.find_bundle(self.media), self.bundle)


class GoodBundleTests(VerifyCase):
    def test_good_bundle_verifies(self):
        self.make()
        plan = self.verify()
        self.assertEqual(plan.name, NAME)
        self.assertEqual(plan.path, self.bundle)
        self.assertFalse(plan.already_imported)
        self.assertEqual(len(plan.images), 2)
        self.assertEqual(plan.counts, {"files": 21, "repos": 1, "rpms": 2, "images": 2, "raw": 1, "ocp": 0})
        self.assertEqual(plan.stable, {"test-oci": "v1.0.0", "test-docker": "v2.0.0"})
        self.assertEqual(self.store.writes, [])
        self.assertEqual(plan.manifest["bundle"]["name"], NAME)
        self.assertEqual({e["catalog"] for e in plan.lock["entries"]},
                         {"test-rpm", "test-raw", "test-oci", "test-docker"})
        total = sum(os.path.getsize(os.path.join(f, n)) for f, _d, ns in os.walk(self.bundle) for n in ns)
        self.assertEqual(plan.size, total)
        with open(os.path.join(self.bundle, "BUNDLE-MANIFEST"), "rb") as fh:
            self.assertEqual(plan.manifest_sha256, hashlib.sha256(fh.read()).hexdigest())

    def test_open_repo_option_uses_repo_open(self):
        self.make(open_repo=True)
        self.assertIn("repos/test-rpm/Packages/pkg-c-1.0-1.noarch.rpm", self.verify().files)

    def test_command_line_makes_a_media(self):
        root = fakes.temp_dir(self)
        dest = os.path.join(root, "media")
        with mock.patch("sys.stdout"):
            self.assertEqual(mtb.main([dest, "--alter", "raw/test-raw/x.txt"]), 0)
        self.bundle = ib.find_bundle(dest)
        self.refused("HASH_MISMATCH")

    def test_images_in_the_plan(self):
        self.make()
        images = {i.catalog: i for i in self.verify().images}
        oci, docker = images["test-oci"], images["test-docker"]
        self.assertEqual((oci.ref, oci.version, oci.platform, oci.form, oci.tag),
                         ("v1.0.0", "v1.0.0", "linux/amd64", "oci", "v1.0.0"))
        self.assertEqual((docker.form, docker.tag), ("docker-v2", "v2.0.0"))
        self.assertTrue(oci.archive.endswith("%s.oci-archive.tar" % oci.digest[7:23]))
        self.assertTrue(docker.archive.endswith("%s.dir.tar" % docker.digest[7:23]))
        self.assertTrue(os.path.isfile(oci.archive) and os.path.isabs(oci.archive))

    def test_file_to_store_map(self):
        self.make()
        files = self.verify().files
        self.assertEqual(files["repos/test-rpm/repodata/repomd.xml"], "repos/%s/test-rpm/repodata/repomd.xml" % NAME)
        self.assertEqual(files["raw/test-raw/x.txt"], "raw/%s/test-raw/x.txt" % NAME)
        self.assertEqual(files["raw/gpg-keys/test-rpm.asc"], "raw/%s/gpg-keys/test-rpm.asc" % NAME)
        for rel in ("resolved.yaml", "BUNDLE-MANIFEST", "bundle-manifest.json", "BUNDLE.md", "BUNDLE.html",
                    "proofs/dnf-read-test-rpm.txt"):
            self.assertEqual(files[rel], "bundles/%s/%s" % (NAME, rel), rel)
        self.assertTrue(any(p.startswith("bundles/%s/vetting/" % NAME) for p in files.values()))
        self.assertFalse(any(p.startswith("images/") for p in files), "images go to the registry, not raw-hosted")

    def test_files_in_the_manifest_only_are_covered(self):
        """repodata, vetting, proofs, resolved.yaml and the docs are in BUNDLE-MANIFEST, not in entries[].files[]."""
        self.make()
        manifest = read_json(os.path.join(self.bundle, "bundle-manifest.json"))
        listed = {f["bundle_path"] for e in manifest["entries"] for f in e["files"]}
        for rel in ("repos/test-rpm/repodata/repomd.xml", "resolved.yaml", "BUNDLE.html"):
            self.assertNotIn(rel, listed)
            self.assertIn(rel, self.verify().files)

    def test_names_with_plus_tilde_caret_are_valid(self):
        self.make()
        with open(os.path.join(self.bundle, "repos", "test-rpm", "Packages", "pkg+a~1^2-1.noarch.rpm"), "w") as fh:
            fh.write("x")
        mtb.sign(self.bundle)
        self.assertIn("repos/test-rpm/Packages/pkg+a~1^2-1.noarch.rpm", self.verify().files)

    def test_an_ocp_folder_is_counted(self):
        self.make()
        for name in ("mirror_000001.tar", "isc.yaml", "images.txt"):
            path = os.path.join(self.bundle, "ocp", "test-ocp", name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                fh.write(name)
        mtb.sign(self.bundle)
        plan = self.verify()
        self.assertEqual(plan.counts["ocp"], 1)
        self.assertEqual(plan.files["ocp/test-ocp/isc.yaml"], "ocp/%s/test-ocp/isc.yaml" % NAME)


class TreeAndHashTests(VerifyCase):
    def test_altered_byte_is_hash_mismatch(self):
        self.make(alter="raw/test-raw/x.txt")
        err = self.refused("HASH_MISMATCH")
        self.assertIn("raw/test-raw/x.txt", err.path)

    def test_altered_manifest_only_file_is_hash_mismatch(self):
        self.make(alter="repos/test-rpm/repodata/repomd.xml")
        self.refused("HASH_MISMATCH")

    def test_listed_file_missing_is_hash_mismatch(self):
        self.make()
        os.remove(os.path.join(self.bundle, "raw", "test-raw", "x.txt"))
        self.refused("HASH_MISMATCH")

    def test_extra_file_refused(self):
        self.make()
        with open(os.path.join(self.bundle, "raw", "extra.txt"), "w") as fh:
            fh.write("not listed")
        err = self.refused("EXTRA_FILE")
        self.assertIn("raw/extra.txt", err.path)

    def test_symlink_refused(self):
        self.make()
        os.symlink("resolved.yaml", os.path.join(self.bundle, "link"))
        self.refused("NOT_A_FILE")

    def test_symlink_in_place_of_a_listed_file_refused(self):
        self.make()
        target = os.path.join(self.bundle, "raw", "test-raw", "x.txt")
        os.rename(target, os.path.join(self.media, "x.copy"))
        os.symlink(os.path.join(self.media, "x.copy"), target)
        self.refused("NOT_A_FILE")

    def test_fifo_refused_without_reading_it(self):
        self.make()
        os.mkfifo(os.path.join(self.bundle, "pipe"))
        self.refused("NOT_A_FILE")

    def test_sha256sum_runs_in_the_bundle_folder(self):
        self.make()
        seen = []
        real = ib.subprocess.run

        def spy(cmd, **kwargs):
            seen.append((cmd, kwargs.get("cwd")))
            return real(cmd, **kwargs)

        self.verify(run=spy)
        self.assertEqual(seen, [(["sha256sum", "--check", "--strict", "--quiet", "BUNDLE-MANIFEST"], self.bundle)])

    def test_missing_bundle_manifest_refused(self):
        self.make()
        os.remove(os.path.join(self.bundle, "BUNDLE-MANIFEST"))
        self.refused("BAD_MANIFEST")


class ManifestRuleTests(VerifyCase):
    def test_lock_file_missing(self):
        self.make()
        fakes.mutate(self.bundle, manifest=lambda m: m["entries"][1]["files"].append(
            {"bundle_path": "raw/test-raw/ghost.txt", "sha256": "0" * 64, "size": 1,
             "record": "vetting/" + "0" * 64 + ".json"}))
        err = self.refused("LOCK_FILE_MISSING")
        self.assertIn("raw/test-raw/ghost.txt", err.path)

    def test_lock_file_with_another_hash_is_lock_file_missing(self):
        self.make()
        fakes.mutate(self.bundle, manifest=lambda m: m["entries"][1]["files"][0].update(sha256="0" * 64))
        self.refused("LOCK_FILE_MISSING")

    def test_lock_sha_mismatch(self):
        self.make()
        fakes.mutate(self.bundle, manifest=lambda m: m["source"].update(lock_sha256="0" * 64), fix_lock_sha=False)
        self.refused("BAD_MANIFEST")

    def test_bundle_name_mismatch(self):
        self.make()
        fakes.mutate(self.bundle, manifest=lambda m: m["bundle"].update(name="target-a-2000.01-2"))
        self.refused("BAD_MANIFEST")

    def test_unsafe_bundle_path(self):
        for bad in ("../x", "/etc/passwd", "a//b", "a/./b", "a/b/", "", "a\\b", "a\x01b"):
            with self.subTest(bad):
                self.make()
                fakes.mutate(self.bundle,
                             manifest=lambda m, bad=bad: m["entries"][1]["files"][0].update(bundle_path=bad))
                self.refused("BAD_MANIFEST")

    def test_repo_without_key_refused(self):
        self.make()
        os.remove(os.path.join(self.bundle, "raw", "gpg-keys", "test-rpm.asc"))

        def drop_key(m):
            for entry in m["entries"]:
                entry["files"] = [f for f in entry["files"] if not f["bundle_path"].startswith("raw/gpg-keys/")]

        fakes.mutate(self.bundle, manifest=drop_key)
        err = self.refused("BAD_MANIFEST")
        self.assertIn("test-rpm", err.path + err.message)

    def test_no_code_reads_ocp_archive_hashes(self):
        """The lock's ocp.archives hashes name DMZ tars. A lock with other hashes still verifies."""
        self.make()

        def add_ocp(lock):
            lock["entries"].append({"catalog": "test-ocp", "ecosystem": "ocp", "mode": "pinned", "state": "current",
                                    "ocp": {"archives": [{"name": "mirror_000001.tar", "sha256": "f" * 64}]}})

        fakes.mutate(self.bundle, lock=add_ocp, manifest=lambda m: m["entries"].append(
            {"catalog": "test-ocp", "mode": "pinned", "version": "x", "state": "current", "files": []}))
        self.verify()

    def test_unreadable_documents_refused(self):
        for name in ("resolved.yaml", "bundle-manifest.json"):
            with self.subTest(name):
                self.make()
                with open(os.path.join(self.bundle, name), "w") as fh:
                    fh.write("[: not a document\n{")
                mtb.sign(self.bundle)
                self.refused("BAD_MANIFEST")

    def test_image_archive_the_lock_does_not_name_refused(self):
        self.make()
        mtb.write_image(os.path.join(self.bundle, "images", "test-oci", "f" * 16 + ".oci-archive.tar"), "oci", "other")
        mtb.sign(self.bundle)
        self.refused("BAD_MANIFEST")


class ImageRuleTests(VerifyCase):
    @staticmethod
    def img(catalog="test-oci", ref="v1.0.0", version="v1.0.0", form="oci"):
        return {"catalog": catalog, "ref": ref, "version": version, "form": form}

    def swap_in_another_image(self, form):
        """Replace a good image's archive with a valid one that has another digest. The name stays."""
        self.make()
        image = self.image(form)
        other = os.path.join(self.media, "other." + ("oci-archive.tar" if form == "oci" else "dir.tar"))
        mtb.write_image(other, form, "a different image")
        shutil.copyfile(other, image.archive)
        fakes.mutate(self.bundle, manifest=lambda m: fakes.rehash(m, self.bundle))
        return image

    def test_oci_digest_mismatch(self):
        image = self.swap_in_another_image("oci")
        err = self.refused("IMAGE_MISSING")
        self.assertIn(image.digest[7:23], err.path)

    def test_dir_tar_digest_mismatch(self):
        image = self.swap_in_another_image("docker-v2")
        err = self.refused("IMAGE_MISSING")
        self.assertIn(image.digest[7:23], err.path)

    def test_lock_names_a_digest_with_no_archive(self):
        self.make()
        fakes.mutate(self.bundle, lock=lambda lock: [e["images"][0].update(digest=DIGEST)
                                                      for e in lock["entries"] if e["catalog"] == "test-oci"])
        self.refused("IMAGE_MISSING")

    def test_image_archive_missing_from_the_media(self):
        self.make()
        docker = self.image("docker-v2")
        os.remove(docker.archive)
        gone = os.path.relpath(docker.archive, self.bundle).replace(os.sep, "/")

        def drop(m):
            for entry in m["entries"]:
                entry["files"] = [f for f in entry["files"] if f["bundle_path"] != gone]

        fakes.mutate(self.bundle, manifest=drop)
        self.refused("IMAGE_MISSING")

    def test_unreadable_archive_is_image_missing(self):
        self.make()
        oci = self.image("oci")
        with open(oci.archive, "wb") as fh:
            fh.write(b"not a tar")
        fakes.mutate(self.bundle, manifest=lambda m: fakes.rehash(m, self.bundle))
        self.refused("IMAGE_MISSING")

    def test_duplicate_ref_refused(self):
        self.make(images=[self.img(), self.img(form="docker-v2")])
        self.refused("BAD_MANIFEST")

    def test_same_ref_in_two_catalogs_is_fine(self):
        self.make(images=[self.img(), self.img(catalog="test-docker", form="docker-v2")])
        self.assertEqual(len(self.verify().images), 2)

    def test_digest_ref_gets_safe_tag(self):
        ref = "sha256:" + "0123456789abcdef" + "0" * 48
        self.make(images=[self.img(ref=ref, version="1.0")])
        plan = self.verify()
        self.assertEqual(plan.images[0].tag, "sha256-0123456789abcdef")
        self.assertEqual(plan.stable, {"test-oci": "sha256-0123456789abcdef"})

    def test_bad_tag_refused(self):
        for ref in ("has space", "-starts-dash", ".dot", "a:b", "a/b", "x" * 129, "", "nïce", "sha256:" + "0" * 63):
            with self.subTest(ref):
                self.make(images=[self.img(ref=ref)])
                self.refused("BAD_MANIFEST")

    def test_bad_catalog_for_a_docker_repo_refused(self):
        for catalog in ("Upper", "-dash", "has space", "a/b", "x" * 200):
            with self.subTest(catalog):
                self.make(images=[self.img(catalog=catalog)])
                self.refused("BAD_MANIFEST")

    def test_stable_follows_natural_order(self):
        self.make(images=[self.img(ref="v1.10.0", version="v1.10.0"),
                          self.img(ref="v1.9.0", version="v1.9.0", form="docker-v2")])
        self.assertEqual(self.verify().stable, {"test-oci": "v1.10.0"})

    def test_stable_ignores_lock_order(self):
        self.make(images=[self.img(ref="v1.9.0", version="v1.9.0"),
                          self.img(ref="v1.10.0", version="v1.10.0", form="docker-v2")])
        self.assertEqual(self.verify().stable, {"test-oci": "v1.10.0"})

    def test_stable_tie_takes_last(self):
        self.make(images=[self.img(ref="first", version="1.0"), self.img(ref="second", version="1.0", form="docker-v2"),
                          self.img(ref="third", version="0.9")])
        self.assertEqual(self.verify().stable, {"test-oci": "second"})

    def test_stable_skips_rows_without_a_version(self):
        self.make(images=[self.img(ref="a", version=None), self.img(ref="b", version="2", form="docker-v2"),
                          self.img(catalog="test-docker", ref="c", version=None)])
        self.assertEqual(self.verify().stable, {"test-oci": "b"})

    def test_natural_key(self):
        key = ib.natural_key
        self.assertGreater(key("v1.10.0"), key("v1.9.0"))
        self.assertGreater(key("2"), key("1"))
        self.assertGreater(key("10.3"), key("9.9"))
        self.assertLess(key("v1.9"), key("v1.9.1"))
        self.assertLess(key("1a"), key("1b"))


class StateAndSpaceTests(VerifyCase):
    def record(self, sha, name=NAME):
        os.makedirs(os.path.join(self.state, "imported"), exist_ok=True)
        with open(os.path.join(self.state, "imported", name + ".json"), "w") as fh:
            json.dump({"bundle": name, "manifest_sha256": sha}, fh)

    def sums_sha(self):
        with open(os.path.join(self.bundle, "BUNDLE-MANIFEST"), "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()

    def test_name_reused(self):
        self.make()
        self.record("0" * 64)
        self.refused("NAME_REUSED")

    def test_name_reused_when_the_record_is_unreadable(self):
        self.make()
        os.makedirs(os.path.join(self.state, "imported"))
        with open(os.path.join(self.state, "imported", NAME + ".json"), "w") as fh:
            fh.write("{not json")
        self.refused("NAME_REUSED")

    def test_already_imported(self):
        self.make()
        self.record(self.sums_sha())
        plan = self.verify()
        self.assertTrue(plan.already_imported)
        self.assertEqual(self.store.writes, [])

    def test_already_imported_still_checks_the_files(self):
        self.make(alter="raw/test-raw/x.txt")
        self.record(self.sums_sha())
        self.refused("HASH_MISMATCH")

    def test_no_space(self):
        self.make()
        size = self.verify().size
        self.refused("NO_SPACE", store=fakes.FakeStore(free=size))
        self.refused("NO_SPACE", store=fakes.FakeStore(free=int(size * 1.1) - 1))
        self.assertEqual(self.verify(store=fakes.FakeStore(free=int(size * 1.1) + 1)).size, size)

    def test_scratch_no_space(self):
        self.make()
        largest = os.path.getsize(self.image("docker-v2").archive)
        with mock.patch.object(ib.shutil, "disk_usage", return_value=USAGE(10 ** 12, 0, largest)) as du:
            self.refused("NO_SPACE")
            du.assert_called_with(self.scratch)
        with mock.patch.object(ib.shutil, "disk_usage", return_value=USAGE(10 ** 12, 0, int(largest * 1.1) + 1)):
            self.verify()

    def test_scratch_is_not_needed_without_a_dir_tar(self):
        self.make(images=[self.img_oci()])
        with mock.patch.object(ib.shutil, "disk_usage", return_value=USAGE(1, 1, 0)):
            self.verify()

    @staticmethod
    def img_oci():
        return {"catalog": "test-oci", "ref": "v1", "version": "1", "form": "oci"}

    def test_store_down(self):
        self.make()
        self.refused("STORE_DOWN", store=fakes.FakeStore(down=True))

    def test_store_down_is_checked_before_space(self):
        self.make()
        self.refused("STORE_DOWN", store=fakes.FakeStore(down=True, free=0))


class HostileNameTests(VerifyCase):
    HOSTILE = {"newline": "a\nb", "dot dot": "../../etc/x", "long": "a" * 10000, "control": "a\x1b[31mb"}

    def test_hostile_names_in_BUNDLE_MANIFEST(self):
        for label, name in self.HOSTILE.items():
            with self.subTest(label):
                self.make()
                with open(os.path.join(self.bundle, "BUNDLE-MANIFEST"), "a", newline="\n") as fh:
                    fh.write("%s  %s\n" % ("0" * 64, name))
                err = self.refused("BAD_MANIFEST")
                self.assertNotIn("\x1b", str(err))

    def test_hostile_names_in_a_bundle_path(self):
        for label, name in self.HOSTILE.items():
            with self.subTest(label):
                self.make()
                fakes.mutate(self.bundle,
                             manifest=lambda m, name=name: m["entries"][1]["files"][0].update(bundle_path=name))
                err = self.refused("BAD_MANIFEST")
                self.assertNotIn("\x1b", str(err))

    def test_hostile_names_in_a_catalog_id(self):
        for label, name in self.HOSTILE.items():
            with self.subTest(label):
                self.make()
                fakes.mutate(self.bundle, lock=lambda lock, name=name: lock["entries"][0].update(catalog=name))
                self.refused("BAD_MANIFEST")

    def test_hostile_catalog_in_an_image_row(self):
        for label, name in self.HOSTILE.items():
            with self.subTest(label):
                self.make()
                fakes.mutate(self.bundle, lock=lambda lock, name=name: [
                    e.update(catalog=name) for e in lock["entries"] if e["catalog"] == "test-oci"])
                self.refused("BAD_MANIFEST")

    def test_error_text_is_cleaned_and_cut(self):
        err = ib.BundleError("BAD_MANIFEST", "a\nb\x1b" + "x" * 500, "why\nnot")
        self.assertLessEqual(len(err.path), 200)
        self.assertLessEqual(len(err.message), 200)
        self.assertNotIn("\n", str(err))
        self.assertNotIn("\x1b", str(err))
        self.assertTrue(str(err).startswith("BAD_MANIFEST"))


if __name__ == "__main__":
    unittest.main()
