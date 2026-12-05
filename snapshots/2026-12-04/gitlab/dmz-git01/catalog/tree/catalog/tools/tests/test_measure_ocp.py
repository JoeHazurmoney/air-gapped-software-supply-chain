"""Tests for the pure parts of measure.py's OCP sizing (story P1-F2-S6 AC0).
Run: python -m unittest discover -s catalog/tools/tests  (needs rpm and yaml: the acquire-tools image)"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "sizing"))
import measure  # noqa: E402

HEX_IDX = "8d13" + "0" * 60
HEX_UBI = "d638" + "1" * 60
ENTRY = {
    "id": "ocp-operators",
    "operators": [
        {"catalog": f"registry.redhat.io/redhat/redhat-operator-index:v4.22@sha256:{HEX_IDX}",
         "name": "file-integrity-operator", "channel": "stable", "version": "1.5.0"},
        {"catalog": f"registry.redhat.io/redhat/redhat-operator-index:v4.22@sha256:{HEX_IDX}",
         "name": "other-operator", "channel": "alpha", "version": "v2.0.0"},
    ],
    "additional_images": [f"registry.access.redhat.com/ubi10/ubi-minimal:10.3-1@sha256:{HEX_UBI}"],
    "estimate_gib": 2,
}


def d(c):
    return "sha256:" + c * 64


INDEX = "reg/idx@" + d("1")
CHILD_A, CHILD_B = "reg/idx@" + d("a"), "reg/idx@" + d("b")
SINGLE = "reg/one@" + d("2")
MANIFESTS = {
    INDEX: {"manifests": [{"digest": d("a")}, {"digest": d("b")}]},
    CHILD_A: {"config": {"digest": d("c1"), "size": 10},
              "layers": [{"digest": d("l1"), "size": 100}, {"digest": d("l2"), "size": 200}]},
    CHILD_B: {"config": {"digest": d("c2"), "size": 20},
              "layers": [{"digest": d("l1"), "size": 100}, {"digest": d("l3"), "size": 300}]},
    SINGLE: {"config": {"digest": d("c3"), "size": 5},
             "layers": [{"digest": d("l3"), "size": 300}, {"digest": d("l4"), "size": 7}]},
}


def fake_inspect(ref):
    return MANIFESTS[ref]


class OcpIsc(unittest.TestCase):
    def test_isc_shape(self):
        isc = measure.ocp_isc(ENTRY)
        self.assertEqual(isc["apiVersion"], "mirror.openshift.io/v2alpha1")
        self.assertEqual(isc["kind"], "ImageSetConfiguration")
        ops = isc["mirror"]["operators"]
        self.assertEqual(len(ops), 1)  # both packages grouped under one catalog
        self.assertEqual(ops[0]["catalog"], f"registry.redhat.io/redhat/redhat-operator-index@sha256:{HEX_IDX}")
        pk = {p["name"]: p["channels"] for p in ops[0]["packages"]}
        self.assertEqual(pk["file-integrity-operator"], [{"name": "stable", "minVersion": "1.5.0", "maxVersion": "1.5.0"}])
        self.assertEqual(pk["other-operator"], [{"name": "alpha", "minVersion": "2.0.0", "maxVersion": "2.0.0"}])
        self.assertEqual(isc["mirror"]["additionalImages"],
                         [{"name": f"registry.access.redhat.com/ubi10/ubi-minimal@sha256:{HEX_UBI}"}])
        self.assertNotIn("platform", isc["mirror"])
        self.assertNotIn("platform", isc)


class ParseMapping(unittest.TestCase):
    def test_source_refs(self):
        text = (f"docker://registry.redhat.io/redhat/redhat-operator-index@sha256:{HEX_IDX}="
                f"docker://127.0.0.1:55000/redhat/redhat-operator-index:sha256-{HEX_IDX}\n"
                f"docker://registry.access.redhat.com/ubi10/ubi-minimal@sha256:{HEX_UBI}="
                f"docker://127.0.0.1:55000/ubi10/ubi-minimal:sha256-{HEX_UBI}\n\n")
        self.assertEqual(measure.parse_mapping(text), [
            f"registry.redhat.io/redhat/redhat-operator-index@sha256:{HEX_IDX}",
            f"registry.access.redhat.com/ubi10/ubi-minimal@sha256:{HEX_UBI}"])


class DropBytes(unittest.TestCase):
    def test_unique_blobs_and_index_multiplier(self):
        seen = set()
        r = measure.ocp_drop_bytes([INDEX, SINGLE], fake_inspect, seen, INDEX)
        # index blobs: c1 10 + l1 100 + l2 200 + c2 20 + l3 300 = 630 (l1 shared, counted once)
        self.assertEqual(r["index_bytes"], 630)
        # SINGLE adds c3 5 + l4 7 (l3 already counted)
        self.assertEqual(r["blob_bytes"], 630 + 12)
        self.assertEqual(r["drop_bytes"], 642 + 2 * 630)
        self.assertEqual(r["images"], 2)
        self.assertIn(d("l4"), seen)

    def test_seen_layers_not_recounted(self):
        seen = {d("l1"), d("l3")}
        r = measure.ocp_drop_bytes([INDEX, SINGLE], fake_inspect, seen, INDEX)
        # index: c1 10 + l2 200 + c2 20 = 230; SINGLE: c3 5 + l4 7
        self.assertEqual(r["index_bytes"], 230)
        self.assertEqual(r["blob_bytes"], 242)
        self.assertEqual(r["drop_bytes"], 242 + 2 * 230)

    def test_two_catalogs_each_get_the_multiplier(self):
        r = measure.ocp_drop_bytes([INDEX, SINGLE], fake_inspect, set(), {INDEX, SINGLE})
        self.assertEqual(r["index_bytes"], 642)
        self.assertEqual(r["drop_bytes"], 642 + 2 * 642)


class Report(unittest.TestCase):
    def test_oci_and_ocp_sections(self):
        cand = {"budget_gib": 25, "copies_on_disk": 3}
        results = [
            {"id": "o1", "ecosystem": "oci", "enabled": True, "bytes": 10, "method": "m", "detail": "d",
             "images": [{"ref": "reg/a:1", "digest": d("a"), "amd64_digest": d("b"), "layers": 1,
                         "bytes": 10, "new_bytes": 10}]},
            {"id": "p1", "ecosystem": "ocp", "enabled": True, "bytes": 20, "method": "m", "detail": "d",
             "images": [{"ref": "reg/idx", "digest": d("c")}]},
        ]
        L, total, _ = measure.report_lines(cand, results)
        text = "\n".join(L)
        self.assertEqual(total, 30)
        self.assertIn("## Images", text)
        self.assertIn("## OpenShift images", text)
        self.assertIn("| `p1` | `reg/idx` | `" + d("c") + "` |", text)
        self.assertEqual(text.count("`reg/idx`"), 1)  # not in the OCI table


class Guards(unittest.TestCase):
    def test_empty_mapping_refused(self):
        with self.assertRaisesRegex(RuntimeError, "no images"):
            measure.check_mapping("x", [], {INDEX})

    def test_catalog_missing_from_mapping_refused(self):
        with self.assertRaisesRegex(RuntimeError, "operator catalog not in mapping"):
            measure.check_mapping("x", [SINGLE], {INDEX})

    def test_ok(self):
        measure.check_mapping("x", [INDEX, SINGLE], {INDEX})


class RepoIds(unittest.TestCase):
    def test_prefix_only_for_repo_urls(self):
        e = {"repo_urls": {"epel": "u"}}
        self.assertEqual(measure.dnf_repo_ids(e, ["epel", "baseos"]), ["sizing-epel", "baseos"])
        self.assertEqual(measure.report_repo_id("sizing-epel"), "epel")
        self.assertEqual(measure.report_repo_id("baseos"), "baseos")

    def test_dnf_args_uses_prefixed_id(self):
        a = measure.dnf_args({"repo_urls": {"epel": "https://x/"}})
        self.assertIn("--repofrompath=sizing-epel,https://x/", a)
        self.assertIn("--setopt=sizing-epel.gpgcheck=0", a)


class Branch(unittest.TestCase):
    def _estimate(self, entry, env, which):
        def boom(*a, **k):
            raise AssertionError("nothing should run")
        with mock.patch.dict(os.environ, env, clear=False):
            with mock.patch.object(measure.shutil, "which", return_value=which):
                with mock.patch.object(measure.subprocess, "run", boom):
                    with mock.patch.object(measure, "run", boom):
                        r = measure.measure_ocp(entry, set())
        self.assertTrue(r["method"].startswith("estimate"))
        self.assertEqual(r["bytes"], 2 * measure.GIB)

    def test_no_oc_mirror(self):
        self._estimate(ENTRY, {"REGISTRY_AUTH_FILE": "/x"}, None)

    def test_no_credential(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("REGISTRY_AUTH_FILE", None)
            self._estimate(ENTRY, {}, "/usr/bin/oc-mirror")

    def test_disabled_entry(self):
        self._estimate(dict(ENTRY, enabled=False), {"REGISTRY_AUTH_FILE": "/x"}, "/usr/bin/oc-mirror")


class DryRunEnv(unittest.TestCase):
    def test_oc_mirror_gets_no_registry_env(self):
        calls = []

        def fake_run(cmd, check=True, env=None):
            calls.append((cmd, env))
            tmp = cmd[-1][len("file://"):]
            d_ = os.path.join(tmp, "working-dir", "dry-run")  # tmp is already .../m2d
            os.makedirs(d_)
            idx = ENTRY["operators"][0]["catalog"].replace(":v4.22", "")
            with open(os.path.join(d_, "mapping.txt"), "w") as f:
                f.write("docker://" + idx + "=docker://127.0.0.1:55000/x:y\n")
            return ""

        def fake_skopeo(ref, auth):
            return {"config": {"digest": d("c"), "size": 1}, "layers": []}

        env = {"REGISTRY_AUTH_FILE": "/a", "REGISTRY_FOO": "1", "PATH": "/bin"}
        entry = dict(ENTRY, operators=ENTRY["operators"][:1])
        with mock.patch.dict(os.environ, env):
            with mock.patch.object(measure.shutil, "which", return_value="/x/oc-mirror"):
                with mock.patch.object(measure, "run", fake_run):
                    with mock.patch.object(measure, "skopeo_raw", fake_skopeo):
                        r = measure.measure_ocp(entry, set())
        self.assertEqual(r["method"], "oc-mirror --v2 --dry-run + skopeo inspect")
        self.assertEqual(len(calls), 1)
        cmd, e = calls[0]
        self.assertEqual(cmd[0], "oc-mirror")
        self.assertIn("/a", cmd)  # credential by --authfile
        self.assertFalse([k for k in e if k.startswith("REGISTRY_")])
        self.assertEqual(e["PATH"], "/bin")


if __name__ == "__main__":
    unittest.main()
