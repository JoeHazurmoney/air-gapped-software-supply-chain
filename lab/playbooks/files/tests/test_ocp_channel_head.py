"""Tests for ocp_channel_head.py (P1-F2-S7). Run in the job images on the PXE VM: run-tests.sh helpers.

The fixtures in fixtures/e2e/fbc/ are the same small catalog in the two shapes `opm render` and
people write: objects one after another as JSON, and YAML documents.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

import ocp_channel_head as och  # noqa: E402

FBC = os.path.join(HERE, "fixtures", "e2e", "fbc")
PKG = "file-integrity-operator"


def bundle(name, version="1.0.0", package=PKG):
    props = [{"type": "olm.gvk", "value": {"kind": "X"}}]
    if version is not None:
        props.append({"type": "olm.package", "value": {"packageName": package, "version": version}})
    return {"schema": "olm.bundle", "name": name, "package": package, "image": "registry.example/b@sha256:" + "0" * 64,
            "properties": props}


def channel(entries, name="stable", package=PKG):
    return {"schema": "olm.channel", "package": package, "name": name, "entries": entries}


class HeadTests(unittest.TestCase):
    def test_head_with_replaces_chain(self):
        docs = [channel([{"name": "a"}, {"name": "b", "replaces": "a"}, {"name": "c", "replaces": "b"}]),
                bundle("a", "1.0.0"), bundle("b", "1.1.0"), bundle("c", "1.2.0")]
        self.assertEqual(och.channel_head(docs, PKG, "stable"), ("c", "1.2.0"))

    def test_head_with_skips(self):
        docs = [channel([{"name": "a"}, {"name": "b"}, {"name": "c", "replaces": "a", "skips": ["b"]}]),
                bundle("a", "1.0.0"), bundle("b", "1.1.0"), bundle("c", "1.2.0")]
        self.assertEqual(och.channel_head(docs, PKG, "stable"), ("c", "1.2.0"))

    def test_two_heads_is_an_error(self):
        docs = [channel([{"name": "a"}, {"name": "b", "replaces": "a"}, {"name": "c", "replaces": "a"}]),
                bundle("b"), bundle("c")]
        with self.assertRaisesRegex(och.HeadError, "two heads"):
            och.channel_head(docs, PKG, "stable")

    def test_no_head_is_an_error(self):
        docs = [channel([{"name": "a", "replaces": "b"}, {"name": "b", "replaces": "a"}]), bundle("a"), bundle("b")]
        with self.assertRaisesRegex(och.HeadError, "no head"):
            och.channel_head(docs, PKG, "stable")

    def test_no_channel_is_an_error(self):
        docs = [channel([{"name": "a"}]), bundle("a")]
        with self.assertRaisesRegex(och.HeadError, "no channel"):
            och.channel_head(docs, PKG, "beta")
        with self.assertRaisesRegex(och.HeadError, "no channel"):
            och.channel_head(docs, "another-package", "stable")

    def test_same_channel_name_in_another_package_is_not_mixed_in(self):
        docs = [channel([{"name": "a"}]), channel([{"name": "z"}], package="other"), bundle("a", "1.0.0")]
        self.assertEqual(och.channel_head(docs, PKG, "stable"), ("a", "1.0.0"))

    def test_head_bundle_without_version_is_an_error(self):
        docs = [channel([{"name": "a"}]), bundle("a", None)]
        with self.assertRaisesRegex(och.HeadError, "no version"):
            och.channel_head(docs, PKG, "stable")

    def test_head_bundle_missing_is_an_error(self):
        docs = [channel([{"name": "a"}])]
        with self.assertRaisesRegex(och.HeadError, "no version"):
            och.channel_head(docs, PKG, "stable")

    def test_a_skipped_entry_that_is_also_listed_is_not_a_head(self):
        docs = [channel([{"name": "a"}, {"name": "b", "skips": ["a"]}]), bundle("a"), bundle("b", "2.0.0")]
        self.assertEqual(och.channel_head(docs, PKG, "stable"), ("b", "2.0.0"))

    def test_bundle_of_another_package_with_the_same_name_is_not_used(self):
        docs = [channel([{"name": "a"}]), bundle("a", "9.9.9", package="other"), bundle("a", "1.0.0")]
        self.assertEqual(och.channel_head(docs, PKG, "stable"), ("a", "1.0.0"))


class LoadTests(unittest.TestCase):
    def test_reads_json_stream_and_yaml(self):
        a = och.load_fbc(os.path.join(FBC, "catalog.json"))
        b = och.load_fbc(os.path.join(FBC, "catalog.yaml"))
        self.assertEqual(a, b)
        self.assertEqual(och.channel_head(a, PKG, "stable"), (PKG + ".v1.5.0", "1.5.0"))
        self.assertEqual(och.channel_head(b, PKG, "stable"), (PKG + ".v1.5.0", "1.5.0"))
        self.assertEqual(och.channel_head(b, PKG, "alpha"), (PKG + ".v1.4.0", "1.4.0"))

    def test_reads_a_folder_and_skips_objects_without_schema(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, PKG))
            with open(os.path.join(d, PKG, "catalog.json"), "w") as f:
                f.write(json.dumps(channel([{"name": "a"}])) + json.dumps({"no": "schema"}) + "\n" + json.dumps(bundle("a", "3.0.0")))
            with open(os.path.join(d, "README.txt"), "w") as f:
                f.write("not config\n")
            docs = och.load_fbc(d)
        self.assertEqual([x["schema"] for x in docs], ["olm.channel", "olm.bundle"])
        self.assertEqual(och.channel_head(docs, PKG, "stable"), ("a", "3.0.0"))

    def test_bad_json_is_a_head_error(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "bad.json")
            with open(p, "w") as f:
                f.write('{"schema": "olm.channel", ')
            with self.assertRaises(och.HeadError):
                och.load_fbc(p)

    def test_missing_path_is_a_head_error(self):
        with self.assertRaises(och.HeadError):
            och.load_fbc(os.path.join(FBC, "nope"))


class CliTests(unittest.TestCase):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = och.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_cli_prints_bundle_and_version(self):
        rc, out, _ = self.run_cli(["--package", PKG, "--channel", "stable", os.path.join(FBC, "catalog.json")])
        self.assertEqual((rc, out), (0, PKG + ".v1.5.0 1.5.0\n"))

    def test_cli_exits_1_on_a_head_error(self):
        rc, out, err = self.run_cli(["--package", PKG, "--channel", "nope", os.path.join(FBC, "catalog.yaml")])
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("no channel", err)

    def test_cli_reads_standard_input_for_a_dash(self):
        with open(os.path.join(FBC, "catalog.json"), encoding="utf-8") as f:
            text = f.read()
        old = sys.stdin
        sys.stdin = io.StringIO(text)
        try:
            rc, out, _ = self.run_cli(["--package", PKG, "--channel", "stable", "-"])
        finally:
            sys.stdin = old
        self.assertEqual((rc, out), (0, PKG + ".v1.5.0 1.5.0\n"))


if __name__ == "__main__":
    unittest.main()
