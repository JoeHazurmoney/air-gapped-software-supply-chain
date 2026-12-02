"""Tests for pilot_images.py (P1-F8-S2, P1-F8-S3). Run in the job images on the PXE VM: run-tests.sh helpers."""
import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

import pilot_images as pi  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "resolved-bundle-3.yaml")
GOOD = "sha256:" + "ab" * 32
RUNNER_DIGEST = "sha256:939239e4f7e0792de2aa55e5d472fa989dffe83e43a4fbc7928dec7c9034828b"


def image(ref="v1", platform="linux/amd64", digest=GOOD, name="app"):
    return {"ref": ref, "platform": platform, "digest": digest,
            "store": {"repo": "approved-docker", "name": name, "tag": "tag"}}


def versioned(version, digest=GOOD, **kw):
    """An image whose ref is its version, as the bundle writes it."""
    img = image(ref=version, digest=digest, **kw)
    if version is not None:
        img["version"] = version
    return img


def entry(catalog, *images):
    e = {"catalog": catalog, "ecosystem": "oci"}
    if images:
        e["images"] = list(images)
    return e


def fixture_text():
    with open(FIXTURE, encoding="utf-8") as f:
        return f.read()


def run(argv, stdin_text):
    out, err = io.StringIO(), io.StringIO()
    with mock.patch("sys.stdin", io.StringIO(stdin_text)), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = pi.main(argv)
    return code, out.getvalue(), err.getvalue()


class ImageRefTests(unittest.TestCase):
    def test_good_pick(self):
        entries = [entry("other", image(ref="x")), entry("app", image(ref="v1"))]
        self.assertEqual(pi.image_ref(entries, "app", "linux/amd64"),
                         {"catalog": "app", "ref": "v1", "digest": GOOD})

    def test_picks_the_platform_asked_for(self):
        arm = image(ref="v1-arm", platform="linux/arm64", digest="sha256:" + "cd" * 32)
        entries = [entry("app", arm, image(ref="v1"))]
        self.assertEqual(pi.image_ref(entries, "app", "linux/amd64")["ref"], "v1")

    def test_missing_catalog(self):
        with self.assertRaisesRegex(ValueError, "catalog nope is not in"):
            pi.image_ref([entry("app", image())], "nope", "linux/amd64")

    def test_no_images(self):
        with self.assertRaisesRegex(ValueError, "catalog app has no images"):
            pi.image_ref([entry("app")], "app", "linux/amd64")

    def test_no_image_on_the_platform(self):
        with self.assertRaisesRegex(ValueError, "catalog app has no image for platform linux/s390x"):
            pi.image_ref([entry("app", image())], "app", "linux/s390x")

    def test_two_images_on_the_platform(self):
        with self.assertRaisesRegex(ValueError, "catalog app has more than one image"):
            pi.image_ref([entry("app", image(ref="a"), image(ref="b"))], "app", "linux/amd64")

    def test_bad_digests(self):
        for bad in (None, "", "sha256:abc", "sha256:" + "AB" * 32, "sha512:" + "ab" * 32,
                    GOOD + "0", " " + GOOD, GOOD + "\n", 42):
            with self.subTest(digest=bad):
                with self.assertRaisesRegex(ValueError, "catalog app image v1 has a digest"):
                    pi.image_ref([entry("app", image(digest=bad))], "app", "linux/amd64")

    def test_images_that_is_not_a_list(self):
        with self.assertRaisesRegex(ValueError, "catalog app has an images list"):
            pi.image_ref([{"catalog": "app", "images": "oops"}], "app", "linux/amd64")


class BundleThreeShapeTests(unittest.TestCase):
    def entries(self):
        return pi._entries(fixture_text())

    def test_runner_image_is_picked(self):
        got = pi.image_ref(self.entries(), "gitlab-runner-image", "linux/amd64")
        self.assertEqual(got, {"catalog": "gitlab-runner-image", "ref": "v19.6.1", "digest": RUNNER_DIGEST})

    def test_two_bootc_images_on_one_platform_fail(self):
        with self.assertRaisesRegex(ValueError, "catalog almalinux-bootc-10.3 has more than one image"):
            pi.image_ref(self.entries(), "almalinux-bootc-10.3", "linux/amd64")

    def test_rpm_entry_has_no_images(self):
        with self.assertRaisesRegex(ValueError, "catalog gitlab-runner-rpm has no images"):
            pi.image_ref(self.entries(), "gitlab-runner-rpm", "linux/amd64")

    def test_busybox_is_absent_and_the_runner_is_not(self):
        self.assertEqual(pi.check_absent(self.entries(), "busybox"), "busybox")
        with self.assertRaisesRegex(ValueError, "catalog gitlab-runner-image carries"):
            pi.check_absent(self.entries(), "gitlab-runner-image")


class AbsentRefTests(unittest.TestCase):
    def test_absent_name_is_returned(self):
        entries = [entry("app", image(name="app")), entry("rpm")]
        self.assertEqual(pi.check_absent(entries, "busybox"), "busybox")

    def test_present_name_names_the_catalog(self):
        entries = [entry("one", image(name="one")), entry("two", image(name="busybox"))]
        with self.assertRaisesRegex(ValueError, "catalog two carries"):
            pi.check_absent(entries, "busybox")

    def test_catalog_with_that_name_and_images_fails(self):
        entries = [entry("busybox", image(name="somewhere-else"))]
        with self.assertRaisesRegex(ValueError, "catalog busybox carries images"):
            pi.check_absent(entries, "busybox")

    def test_catalog_with_that_name_and_no_images_is_absent(self):
        self.assertEqual(pi.check_absent([entry("busybox")], "busybox"), "busybox")

    def test_image_without_a_store_is_skipped(self):
        bare = {"ref": "v1", "platform": "linux/amd64", "digest": GOOD}
        self.assertEqual(pi.check_absent([entry("app", bare)], "x"), "x")


class BootcPairTests(unittest.TestCase):
    D1 = "sha256:" + "11" * 32
    D2 = "sha256:" + "22" * 32
    D3 = "sha256:" + "33" * 32

    def test_pair_from_bundle_3(self):
        got = pi.bootc_pair(pi._entries(fixture_text()), "almalinux-bootc-10.3", "linux/amd64")
        self.assertEqual(got["catalog"], "almalinux-bootc-10.3")
        self.assertEqual(got["older"]["ref"], "10.3-20261117")
        self.assertEqual(got["newer"]["ref"], "10.3-20261121")
        self.assertEqual(got["older"]["version"], "10.3-20261117")
        self.assertEqual(got["newer"]["version"], "10.3-20261121")
        self.assertTrue(got["older"]["digest"].startswith("sha256:32d6ada8"))
        self.assertTrue(got["newer"]["digest"].startswith("sha256:1dcb742a"))

    def test_pair_sorts_by_numbers_not_text(self):
        entries = [entry("app", versioned("10.10", self.D1), versioned("10.9", self.D2))]
        got = pi.bootc_pair(entries, "app", "linux/amd64")
        self.assertEqual((got["older"]["ref"], got["newer"]["ref"]), ("10.9", "10.10"))

    def test_middle_image_is_ignored(self):
        entries = [entry("app", versioned("2", self.D2), versioned("3", self.D3), versioned("1", self.D1))]
        got = pi.bootc_pair(entries, "app", "linux/amd64")
        self.assertEqual((got["older"]["ref"], got["newer"]["ref"]), ("1", "3"))

    def test_other_platform_is_ignored(self):
        arm = versioned("9", self.D3, platform="linux/arm64")
        entries = [entry("app", arm, versioned("1", self.D1), versioned("2", self.D2))]
        got = pi.bootc_pair(entries, "app", "linux/amd64")
        self.assertEqual((got["older"]["ref"], got["newer"]["ref"]), ("1", "2"))

    def fails(self, entries, catalog="app"):
        with self.assertRaisesRegex(ValueError, "catalog %s" % catalog):
            pi.bootc_pair(entries, catalog, "linux/amd64")

    def test_equal_versions_fail(self):
        self.fails([entry("app", versioned("1.0", self.D1), versioned("1.00", self.D2))])

    def test_equal_digests_fail(self):
        self.fails([entry("app", versioned("1", self.D1), versioned("2", self.D1))])

    def test_single_image_fails(self):
        self.fails([entry("app", versioned("1", self.D1))])

    def test_missing_version_fails(self):
        self.fails([entry("app", versioned("1", self.D1), versioned(None, self.D2))])

    def test_version_without_digits_fails(self):
        self.fails([entry("app", versioned("1", self.D1), versioned("latest", self.D2))])

    def test_bad_digest_fails(self):
        self.fails([entry("app", versioned("1", self.D1), versioned("2", "sha256:abc"))])
        self.fails([entry("app", versioned("1", None), versioned("2", self.D2))])

    def test_missing_catalog_fails(self):
        self.fails([entry("app", versioned("1", self.D1), versioned("2", self.D2))], catalog="nope")

    def test_catalog_without_images_fails(self):
        self.fails([entry("app")])


class MainTests(unittest.TestCase):
    def test_image_ref_prints_one_json_line(self):
        code, out, err = run(["image-ref", "--catalog", "gitlab-runner-image", "--platform", "linux/amd64"],
                             fixture_text())
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.count("\n"), 1)
        self.assertEqual(json.loads(out), {"catalog": "gitlab-runner-image", "ref": "v19.6.1",
                                           "digest": RUNNER_DIGEST})

    def test_image_ref_failure(self):
        code, out, err = run(["image-ref", "--catalog", "almalinux-bootc-10.3", "--platform", "linux/amd64"],
                             fixture_text())
        self.assertEqual((code, out), (1, ""))
        self.assertIn("more than one image", err)
        self.assertEqual(err.count("\n"), 1)

    def test_absent_ref_prints_the_name(self):
        code, out, err = run(["absent-ref", "--name", "busybox"], fixture_text())
        self.assertEqual((code, out, err), (0, "busybox\n", ""))

    def test_absent_ref_failure(self):
        code, out, err = run(["absent-ref", "--name", "gitlab-runner-image"], fixture_text())
        self.assertEqual((code, out), (1, ""))
        self.assertIn("catalog gitlab-runner-image carries", err)

    def test_cli_bootc_pair_prints_json(self):
        code, out, err = run(["bootc-pair", "--catalog", "almalinux-bootc-10.3", "--platform", "linux/amd64"],
                             fixture_text())
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.count("\n"), 1)
        got = json.loads(out)
        self.assertEqual(got["catalog"], "almalinux-bootc-10.3")
        self.assertEqual((got["older"]["ref"], got["newer"]["ref"]), ("10.3-20261117", "10.3-20261121"))

    def test_cli_bootc_pair_failure_exits_1_with_stderr(self):
        code, out, err = run(["bootc-pair", "--catalog", "gitlab-runner-image", "--platform", "linux/amd64"],
                             fixture_text())
        self.assertEqual((code, out), (1, ""))
        self.assertIn("catalog gitlab-runner-image", err)
        self.assertEqual(err.count("\n"), 1)

    def test_malformed_input_is_one_line_not_a_traceback(self):
        for text in ("a: [unclosed", "just a string", "- a\n- b\n", "entries: nope\n",
                     "entries:\n  - plain\n", ""):
            for argv in (["image-ref", "--catalog", "c", "--platform", "p"],
                         ["bootc-pair", "--catalog", "c", "--platform", "p"], ["absent-ref", "--name", "n"]):
                with self.subTest(text=text, cmd=argv[0]):
                    code, out, err = run(argv, text)
                    self.assertEqual((code, out), (1, ""))
                    self.assertEqual(err.count("\n"), 1)
                    self.assertNotIn("Traceback", err)


if __name__ == "__main__":
    unittest.main()
