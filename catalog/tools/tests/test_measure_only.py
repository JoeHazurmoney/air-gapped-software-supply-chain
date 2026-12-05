"""Tests for measure.py --only on an image or a file (story P1-F1-S10, #203).
Run: python -m unittest discover -s catalog/tools/tests  (needs yaml: the catalog-tools image)"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "sizing"))
import measure  # noqa: E402

CAND = {
    "budget_gib": 25,
    "copies_on_disk": 4,
    "rpm": [{"id": "some-rpm", "repos": ["baseos"], "packages": ["x"]}],
    "oci": [{"id": "gitlab-ee-image", "ref": "reg/gitlab-ee:1"}, {"id": "other-image", "ref": "reg/o:1"}],
    "raw": [{"id": "syft", "url": "https://example.test/syft.tar.gz"}],
    "ocp": [{"id": "ocp-operators"}],
}
OLD = [
    {"id": "some-rpm", "ecosystem": "rpm", "enabled": True, "bytes": 10},
    {"id": "gitlab-ee-image", "ecosystem": "oci", "enabled": True, "size_bytes": 100, "bytes": 100},
    {"id": "other-image", "ecosystem": "oci", "enabled": True, "bytes": 7},
    {"id": "syft", "ecosystem": "raw", "enabled": True, "bytes": 5},
    {"id": "ocp-operators", "ecosystem": "ocp", "enabled": True, "bytes": 9},
]


class OnlyImageOrFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        import yaml
        with open(os.path.join(self.tmp.name, "candidates.yaml"), "w", encoding="utf-8") as f:
            yaml.safe_dump(CAND, f)
        self.measured = os.path.join(self.tmp.name, "measured.json")
        with open(self.measured, "w", encoding="utf-8") as f:
            json.dump(OLD, f)

    def run_main(self, argv, **patches):
        err = io.StringIO()
        with mock.patch.object(measure, "HERE", self.tmp.name), \
                mock.patch.object(measure, "CATALOG", self.tmp.name), \
                mock.patch.object(measure, "write_report", return_value=(1, 2)), \
                mock.patch.object(measure, "run", mock.Mock(return_value="")), \
                mock.patch.dict(os.environ, {}, clear=True), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            for name, value in patches.items():
                stack = mock.patch.object(measure, name, value)
                stack.start()
                self.addCleanup(stack.stop)
            code = measure.main(argv)
        with open(self.measured, encoding="utf-8") as f:
            return code, json.load(f), err.getvalue()

    def test_only_oci_merges_one_record(self):
        new = {"id": "gitlab-ee-image", "size_bytes": 1}
        m = mock.Mock(return_value=new)
        code, data, _ = self.run_main(["--only", "gitlab-ee-image"], measure_oci=m)
        self.assertEqual(code, 0)
        self.assertEqual(m.call_count, 1)
        self.assertEqual(m.call_args[0][0]["id"], "gitlab-ee-image")
        self.assertEqual([r["id"] for r in data], [r["id"] for r in OLD])
        self.assertEqual(data[1], new)
        self.assertEqual(data[0], OLD[0])
        self.assertEqual(data[2:], OLD[2:])

    def test_only_raw_merges_one_record(self):
        new = {"id": "syft", "bytes": 55}
        m = mock.Mock(return_value=new)
        code, data, _ = self.run_main(["--only", "syft"], measure_raw=m)
        self.assertEqual(code, 0)
        self.assertEqual(m.call_args[0][0]["id"], "syft")
        self.assertEqual(data[3], new)
        self.assertEqual(data[:3], OLD[:3])
        self.assertEqual(data[4:], OLD[4:])

    def test_only_unknown_id_exits_2(self):
        m = mock.Mock()
        code, data, err = self.run_main(["--only", "nope"], measure_oci=m, measure_raw=m, measure_rpm=m)
        self.assertEqual(code, 2)
        self.assertIn("nope", err)
        m.assert_not_called()
        self.assertEqual(data, OLD)

    def test_only_ocp_id_is_refused_naming_202(self):
        m = mock.Mock()
        code, data, err = self.run_main(["--only", "ocp-operators"], measure_oci=m, measure_raw=m, measure_rpm=m)
        self.assertEqual(code, 2)
        self.assertIn("#202", err)
        m.assert_not_called()
        self.assertEqual(data, OLD)

    def test_only_needs_an_id(self):
        code, data, _ = self.run_main(["--only"])
        self.assertEqual(code, 2)
        self.assertEqual(data, OLD)


if __name__ == "__main__":
    unittest.main()
