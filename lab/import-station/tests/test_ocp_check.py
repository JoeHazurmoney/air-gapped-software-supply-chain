"""The pure OpenShift checks (P1-F8-S5, #176): the plan, the mapping and the cluster files must point only
at target A's registry.

The tests run on the spike's real oc-mirror output in `fixtures/ocp/`, read through `ocphelp.unspike`.
Each failing case changes one thing in that real output, so a test fails for the rule it names.
"""
import contextlib
import copy
import importlib
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest

import yaml

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import import_bundle as ib  # noqa: E402
import ocp_check as oc  # noqa: E402
import ocphelp  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
STATION = os.path.dirname(HERE)
LAB = os.path.normpath(os.path.join(STATION, ".."))
RELEASE_BIN = os.path.join(LAB, "seed", "release", "bin")
VETTING_BIN = os.path.join(LAB, "seed", "vetting", "bin")

REG = "10.77.0.140:5000"
CATALOG = "redhat/redhat-operator-index"
OTHER_DIGEST = "sha256:" + "ee" * 32
SUMS = ocphelp.fixture_text("BUNDLE-MANIFEST")
MANIFEST = ocphelp.fixture_text("bundle-manifest.json")


def bundle():
    return oc.bundle_facts(MANIFEST, "ocp-operators", oc.parse_sums(SUMS))


def images():
    return oc.read_images(ocphelp.fixture_text("images.txt"))


def expected():
    f = bundle()
    return oc.expected_images(images(), f["pinned"], f["rebuilt"])


@contextlib.contextmanager
def loaded_from(folder, name, stub=()):
    """Import `name` from `folder`, then forget every module the import brought in.

    The vetting and release folders both hold modules named `nexus` and `registry`. Forgetting them
    keeps one load from feeding the next, and keeps these folders out of the other tests.
    `stub` names modules the import needs but the test never calls. One that is not installed is
    replaced by an empty module, only while this block runs.
    """
    before = set(sys.modules)
    sys.path.append(folder)
    try:
        for missing in stub:
            if importlib.util.find_spec(missing) is None:
                sys.modules[missing] = types.ModuleType(missing)
        yield importlib.import_module(name)
    finally:
        sys.path.remove(folder)
        for added in set(sys.modules) - before:
            del sys.modules[added]


class FixtureTests(unittest.TestCase):
    def test_unspike_leaves_no_spike_prefix_in_any_fixture_text(self):
        self.assertNotIn("spike-f8s5", ocphelp.fixture_text("mapping.txt"))
        folder = ocphelp.cluster_dir(self)
        names = os.listdir(folder)
        self.assertEqual(len(names), 3)
        for name in names:
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                self.assertNotIn("spike-f8s5", fh.read(), name)


class BundleFactsTests(unittest.TestCase):
    def test_parse_sums_and_bundle_facts(self):
        facts = ocphelp.facts()
        got = bundle()
        self.assertEqual(got["rebuilt"], "sha256:" + facts["rebuilt_catalog_tag"][len("sha256-"):])
        self.assertEqual(got["pinned"], "sha256:e977f3357274000aadf0a0ef2d5139095d4a182949934827140ba156c40f65de")
        self.assertEqual(got["oc_mirror"], facts["tools_oc_mirror"])
        self.assertEqual(got["image_count"], 4)
        self.assertEqual(got["tars"], [("ocp/ocp-operators/mirror_000001.tar", 5101842432)])
        self.assertEqual(got["tar_size"], 5101842432)

    def test_side_files_are_named_beside_the_tar_and_hashed_from_the_sums(self):
        sums = oc.parse_sums(SUMS)
        got = oc.bundle_facts(MANIFEST, "ocp-operators", sums)
        self.assertEqual(got["side"], {"isc.yaml": "ocp/ocp-operators/isc.yaml",
                                       "images.txt": "ocp/ocp-operators/images.txt"})
        for path in list(got["side"].values()) + [t[0] for t in got["tars"]]:
            self.assertEqual(got["hashes"][path], sums[path])
        self.assertEqual(len(got["hashes"]), 3)
        for name in ("ocp/ocp-operators/isc.yaml", "ocp/ocp-operators/images.txt", "ocp/ocp-operators/mirror_000001.tar"):
            without = {k: v for k, v in sums.items() if k != name}
            with self.assertRaises(oc.OcpError) as ctx:
                oc.bundle_facts(MANIFEST, "ocp-operators", without)
            self.assertEqual(ctx.exception.code, "OCP_HASH_MISMATCH", name)

    def test_bundle_facts_sums_several_tars(self):
        doc = json.loads(MANIFEST)
        files = doc["entries"][0]["files"]
        files.append({"bundle_path": "ocp/ocp-operators/mirror_000002.tar", "sha256": "0" * 64, "size": 7})
        sums = oc.parse_sums(SUMS)
        sums["ocp/ocp-operators/mirror_000002.tar"] = "ab" * 32
        got = oc.bundle_facts(json.dumps(doc), "ocp-operators", sums)
        self.assertEqual([t[0] for t in got["tars"]],
                         ["ocp/ocp-operators/mirror_000001.tar", "ocp/ocp-operators/mirror_000002.tar"])
        self.assertEqual(got["tar_size"], 5101842432 + 7)
        self.assertEqual(got["hashes"]["ocp/ocp-operators/mirror_000002.tar"], "ab" * 32)

    def test_bundle_facts_refuses_a_bad_plan(self):
        sums = oc.parse_sums(SUMS)

        def fails(doc, catalog="ocp-operators"):
            with self.assertRaises(oc.OcpError) as ctx:
                oc.bundle_facts(json.dumps(doc), catalog, sums)
            self.assertEqual(ctx.exception.code, "OCP_PLAN_MISMATCH")

        fails(json.loads(MANIFEST), catalog="other")
        doc = json.loads(MANIFEST)
        del doc["entries"][0]["ocp"]["rebuilt_catalog_digest"]
        fails(doc)
        doc = json.loads(MANIFEST)
        doc["entries"][0]["files"].append({"bundle_path": "ocp/elsewhere/mirror_000002.tar", "sha256": "0" * 64,
                                           "size": 1})
        fails(doc)
        doc = json.loads(MANIFEST)
        doc["entries"][0]["files"] = []
        fails(doc)
        doc = json.loads(MANIFEST)
        del doc["tools"]
        fails(doc)
        with self.assertRaises(oc.OcpError) as ctx:
            oc.bundle_facts("not json", "ocp-operators", sums)
        self.assertEqual(ctx.exception.code, "OCP_PLAN_MISMATCH")

    def test_bundle_facts_refuses_a_negative_size_and_a_repeated_tar(self):
        sums = oc.parse_sums(SUMS)
        doc = json.loads(MANIFEST)
        doc["entries"][0]["files"][0]["size"] = -5
        with self.assertRaises(oc.OcpError) as ctx:
            oc.bundle_facts(json.dumps(doc), "ocp-operators", sums)
        self.assertEqual(ctx.exception.code, "OCP_PLAN_MISMATCH")
        doc = json.loads(MANIFEST)
        doc["entries"][0]["files"].append(dict(doc["entries"][0]["files"][0]))
        with self.assertRaises(oc.OcpError) as ctx:
            oc.bundle_facts(json.dumps(doc), "ocp-operators", sums)
        self.assertEqual(ctx.exception.code, "OCP_PLAN_MISMATCH")

    def test_parse_sums_refuses_a_bad_line(self):
        with self.assertRaises(oc.OcpError) as ctx:
            oc.parse_sums("not a sum line\n")
        self.assertEqual(ctx.exception.code, "OCP_HASH_MISMATCH")

    def test_store_path_puts_the_bundle_after_ocp(self):
        path = "ocp/ocp-operators/mirror_000001.tar"
        got = oc.store_path("target-a-2026.11-4", path)
        self.assertEqual(got, "ocp/target-a-2026.11-4/ocp-operators/mirror_000001.tar")
        self.assertEqual(got, ib._store_place("target-a-2026.11-4", path))
        for bad in ("repos/x", "bundle-manifest.json", "ocp/"):
            with self.assertRaises(oc.OcpError) as ctx:
                oc.store_path("target-a-2026.11-4", bad)
            self.assertEqual(ctx.exception.code, "OCP_PLAN_MISMATCH")


RELEASE_FILE = "release=4.22.22\ntarball_sha256=" + "ab" * 32 + "\n"


class ToolTests(unittest.TestCase):
    def test_check_tool_accepts_the_matching_release(self):
        self.assertEqual(oc.check_tool(RELEASE_FILE, "4.22.22"),
                         {"release": "4.22.22", "tarball_sha256": "ab" * 32})

    def test_check_tool_mismatch_is_version_mismatch(self):
        for text, wanted in ((RELEASE_FILE, "4.22.23"), ("", "4.22.22"), ("release=4.22.22\n", "4.22.22"),
                             ("release=latest\ntarball_sha256=" + "ab" * 32, "latest")):
            with self.assertRaises(oc.OcpError) as ctx:
                oc.check_tool(text, wanted)
            self.assertEqual(ctx.exception.code, "OCP_VERSION_MISMATCH", text)

    @unittest.skipUnless(os.path.isfile(os.path.join(VETTING_BIN, "ocp_promote.py")),
                         "lab/seed/vetting/bin is not beside lab/import-station in this copy of the tree")
    def test_check_tool_agrees_with_ocp_promote(self):
        """Same values on a good file, same failure on a bad one. The codes differ: promote says
        VERSION_MISMATCH, the station says OCP_VERSION_MISMATCH."""
        try:
            with loaded_from(VETTING_BIN, "ocp_promote", stub=("jsonschema",)) as promote:
                tmp = tempfile.mkdtemp()
                self.addCleanup(shutil.rmtree, tmp, True)
                path = os.path.join(tmp, "release")
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(RELEASE_FILE)
                good = promote.installed_release(path)
                self.assertEqual(oc.check_tool(RELEASE_FILE, good["release"]), good)
                # The wrong release: promote reads it, the caller compares. check_tool compares itself.
                with self.assertRaises(oc.OcpError):
                    oc.check_tool(RELEASE_FILE, "4.21.0")
                # An unreadable file: promote can't read it, check_tool is given nothing to parse.
                with self.assertRaises(promote.SetFault) as old:
                    promote.installed_release(os.path.join(tmp, "missing"))
                self.assertEqual(old.exception.code, "VERSION_MISMATCH")
                with self.assertRaises(oc.OcpError) as new:
                    oc.check_tool("", "4.22.22")
                self.assertEqual(new.exception.code, "OCP_VERSION_MISMATCH")
                # A file that is read but wrong in form fails in both.
                for text in ("release=4.22.22\n", "release=x\ntarball_sha256=" + "ab" * 32 + "\n"):
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(text)
                    with self.assertRaises(promote.SetFault):
                        promote.installed_release(path)
                    with self.assertRaises(oc.OcpError):
                        oc.check_tool(text, "4.22.22")
        except ImportError as err:
            self.skipTest("ocp_promote could not be imported here (%s)" % err)


class ImageListTests(unittest.TestCase):
    def test_read_images_returns_host_path_digest(self):
        got = images()
        self.assertEqual(len(got), 4)
        self.assertIn(("registry.access.redhat.com", "ubi10/ubi-minimal",
                       "sha256:d63890a635f8f19177bce1775f74f587a47f4456844f1392456c4e3673a48753"), got)
        self.assertEqual(oc.read_images("\n\n"), [])
        for bad in ("registry.redhat.io/x:tag", "registry.redhat.io/x@sha256:12", "noslash@sha256:" + "a" * 64,
                    "registry.redhat.io/../x@sha256:" + "a" * 64):
            with self.assertRaises(oc.OcpError) as ctx:
                oc.read_images(bad)
            self.assertEqual(ctx.exception.code, "OCP_PLAN_MISMATCH", bad)

    def test_catalog_path_and_catalog_tag(self):
        f = bundle()
        self.assertEqual(oc.catalog_path(images(), f["pinned"]), CATALOG)
        self.assertEqual(oc.catalog_tag(f["rebuilt"]), ocphelp.facts()["rebuilt_catalog_tag"])

    def test_expected_images_swaps_only_the_catalog(self):
        f = bundle()
        got = oc.expected_images(images(), f["pinned"], f["rebuilt"])
        self.assertEqual(len(got), 4)
        self.assertIn((CATALOG, f["rebuilt"]), got)
        self.assertNotIn((CATALOG, f["pinned"]), got)
        self.assertEqual(got - {(CATALOG, f["rebuilt"])}, {(p, d) for _, p, d in images() if d != f["pinned"]})

    def test_expected_images_needs_exactly_one_pinned_match(self):
        f = bundle()
        for pinned in (OTHER_DIGEST,):
            with self.assertRaises(oc.OcpError) as ctx:
                oc.expected_images(images(), pinned, f["rebuilt"])
            self.assertEqual(ctx.exception.code, "OCP_PLAN_MISMATCH")
        twice = images() + [("registry.redhat.io", "redhat/other", f["pinned"])]
        with self.assertRaises(oc.OcpError) as ctx:
            oc.catalog_path(twice, f["pinned"])
        self.assertEqual(ctx.exception.code, "OCP_PLAN_MISMATCH")


class MappingTests(unittest.TestCase):
    def check(self, text=None, registry=REG):
        f = bundle()
        text = ocphelp.fixture_text("mapping.txt") if text is None else text
        oc.check_mapping(text, expected(), registry, f["rebuilt"])

    def fails(self, text, registry=REG):
        with self.assertRaises(oc.OcpError) as ctx:
            self.check(text, registry)
        self.assertEqual(ctx.exception.code, "OCP_PLAN_MISMATCH")
        return ctx.exception

    def test_mapping_matches_the_fixture(self):
        text = ocphelp.fixture_text("mapping.txt")
        self.assertIn(":sha256-", text)   # tag-form sources
        self.assertRegex(text, r"redhat-operator-index:[0-9a-f]{32}=")   # the catalog's meaningless source tag
        self.check()

    def test_mapping_with_an_extra_image_fails(self):
        extra = ("docker://127.0.0.1:55000/evil/x:sha256-%s=docker://%s/ocp/evil/x:sha256-%s\n" % ("cc" * 32, REG, "cc" * 32))
        err = self.fails(ocphelp.fixture_text("mapping.txt") + extra)
        self.assertIn("evil/x", err.message)

    def test_mapping_with_a_missing_image_fails(self):
        lines = ocphelp.fixture_text("mapping.txt").splitlines()
        self.fails("\n".join(lines[1:]))

    def test_mapping_to_another_registry_fails(self):
        text = ocphelp.fixture_text("mapping.txt")
        self.fails(text.replace("=docker://%s/ocp/" % REG, "=docker://quay.io/ocp/"))
        self.fails(text.replace("=docker://%s/ocp/" % REG, "=docker://%s/other/" % REG))
        self.fails(text, registry="10.77.0.141:5000")

    def test_mapping_from_a_foreign_cache_fails(self):
        text = ocphelp.fixture_text("mapping.txt")
        self.fails(text.replace("docker://127.0.0.1:55000/", "docker://quay.io/"))

    def test_mapping_dest_path_and_tag_must_follow_the_source(self):
        text = ocphelp.fixture_text("mapping.txt")
        self.fails(text.replace("=docker://%s/ocp/ubi10/ubi-minimal" % REG, "=docker://%s/ocp/ubi10/other" % REG))
        self.fails(text.replace("ubi-minimal:sha256-d63890", "ubi-minimal:sha256-d63891", 1))
        self.fails(text.replace("ubi-minimal:sha256-d63890a635", "ubi-minimal:latest", 1))

    def test_mapping_catalog_dest_tag_must_be_the_rebuilt_one(self):
        text = ocphelp.fixture_text("mapping.txt")
        tag = ocphelp.facts()["rebuilt_catalog_tag"]
        self.assertIn(tag, text)
        self.fails(text.replace("redhat-operator-index:" + tag, "redhat-operator-index:" + tag[:-1] + "0"))
        self.fails(text.replace("redhat-operator-index:" + tag, "redhat-operator-index:latest"))

    def test_mapping_refuses_a_line_that_is_not_a_pair(self):
        self.fails("docker://127.0.0.1:55000/a:b\n")


def edit_docs(testcase, folder, name, change):
    """Load the file's documents, let `change` edit them, and write them back."""
    path = os.path.join(folder, name)
    with open(path, encoding="utf-8") as fh:
        docs = list(yaml.safe_load_all(fh))
    change(docs)
    with open(path, "w", encoding="utf-8") as fh:
        yaml.safe_dump_all(docs, fh)


class ClusterTests(unittest.TestCase):
    def setUp(self):
        self.f = bundle()
        self.folder = ocphelp.cluster_dir(self)
        self.images = images()

    def run_check(self):
        return oc.check_cluster_files(self.folder, REG, self.images, self.f["pinned"], self.f["rebuilt"])

    def fails(self, code="OCP_FOREIGN_MIRROR"):
        with self.assertRaises(oc.OcpError) as ctx:
            self.run_check()
        self.assertEqual(ctx.exception.code, code)
        return ctx.exception

    def write(self, name, text):
        with open(os.path.join(self.folder, name), "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_cluster_files_pass_on_the_fixture(self):
        report = self.run_check()
        self.assertEqual(sorted(report.files), sorted(ocphelp.facts()["cluster_files"]))
        self.assertEqual(len(report.files), 3)
        self.assertEqual(report.mirrors, {"registry.redhat.io/compliance": ["%s/ocp/compliance" % REG],
                                          "registry.access.redhat.com/ubi10": ["%s/ocp/ubi10" % REG]})
        self.assertEqual(report.tag_mirrors, {})
        tag = ocphelp.facts()["rebuilt_catalog_tag"]
        self.assertEqual(sorted(report.catalog_tags), [("ocp/" + CATALOG, tag), ("ocp/" + CATALOG, tag)])

    def test_idms_second_document_is_checked(self):
        def change(docs):
            self.assertEqual(len(docs), 2)
            docs[1]["spec"]["imageDigestMirrors"][0]["mirrors"][0] = "quay.io/x"
        edit_docs(self, self.folder, "idms-oc-mirror.yaml", change)
        self.assertIn("idms-oc-mirror.yaml", self.fails().message)

    def test_foreign_mirror_fails(self):
        def change(docs):
            docs[0]["spec"]["imageDigestMirrors"][0]["mirrors"] = ["quay.io/x"]
        edit_docs(self, self.folder, "idms-oc-mirror.yaml", change)
        err = self.fails()
        self.assertIn("idms-oc-mirror.yaml", err.message)
        self.assertIn("mirrors", err.message)

    def test_a_mirror_must_be_under_the_registry_and_ocp(self):
        for bad in ("%s/other/compliance" % REG, "%s/ocp" % REG, "10.77.0.140:50000/ocp/compliance",
                    "%s/ocp/../x" % REG, "%s/ocp/compliance@sha256:%s" % (REG, "a" * 64)):
            self.folder = ocphelp.cluster_dir(self)

            def change(docs, bad=bad):
                docs[0]["spec"]["imageDigestMirrors"][0]["mirrors"] = [bad]
            edit_docs(self, self.folder, "idms-oc-mirror.yaml", change)
            self.fails()

    def test_foreign_string_in_unnamed_field_fails(self):
        def change(docs):
            docs[0]["metadata"]["annotations"]["note"] = "quay.io/x@sha256:" + "a" * 64
        edit_docs(self, self.folder, "cs-redhat-operator-index-sha256-ab60b.yaml", change)
        err = self.fails()
        self.assertIn("cs-redhat-operator-index-sha256-ab60b.yaml", err.message)
        self.assertIn("note", err.message)

    CS = "cs-redhat-operator-index-sha256-ab60b.yaml"
    CC = "cc-redhat-operator-index-sha256-ab60b.yaml"

    def annotate(self, value=None, key="note", name=CS):
        """Put one annotation in a cluster file."""
        def change(docs):
            docs[0]["metadata"]["annotations"][key] = value
        edit_docs(self, self.folder, name, change)

    def test_foreign_string_in_a_list_fails(self):
        def change(docs):
            docs[0]["spec"]["extra"] = [{"image": "registry.example.com/a/b:1"}]
        edit_docs(self, self.folder, self.CS, change)
        self.fails()

    def test_foreign_string_as_a_mapping_key_fails(self):
        self.annotate("v", key="quay.io/x@sha256:" + "a" * 64)
        err = self.fails()
        self.assertIn("key", err.message)

    def test_a_dotted_key_does_not_pass_for_the_catalog_field(self):
        """F1: a top-level key `spec.image` must not share the skip of the real spec.image."""
        def change(docs):
            docs[0]["spec.image"] = "quay.io/evil/x@sha256:" + "a" * 64
        edit_docs(self, self.folder, self.CS, change)
        self.fails()

        def change_cc(docs):
            docs[0]["spec.source.image.ref"] = "quay.io/evil/x@sha256:" + "a" * 64
        edit_docs(self, self.folder, self.CC, change_cc)
        self.fails()

    def test_a_nested_kind_is_scanned(self):
        def change(docs):
            docs[0]["metadata"]["kind"] = "quay.io/evil/x@sha256:" + "a" * 64
        edit_docs(self, self.folder, self.CS, change)
        self.fails()

    def test_unreadable_yaml_node_types_fail_closed(self):
        """F2: !!binary, !!set and !!omap load as bytes, a set and tuples. A string could hide in them."""
        b64 = "cXVheS5pby94QHNoYTI1NjphYWFh"   # base64 of a quay.io reference
        for line in ("note: !!binary %s" % b64, "note: !!set {a: null}", "note: !!omap [a: b]",
                     "note: !!pairs [a: b]"):
            self.folder = ocphelp.cluster_dir(self)
            path = os.path.join(self.folder, self.CS)
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn("    createdBy: oc-mirror v2\n", text)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text.replace("    createdBy: oc-mirror v2\n", "    createdBy: oc-mirror v2\n    %s\n" % line))
            err = self.fails()
            self.assertIn(self.CS, err.message, line)
            self.assertIn("note", err.message, line)

    def test_the_wide_net_sees_hosts_with_no_dot_and_ipv6(self):
        digest = "@sha256:" + "a" * 64
        for bad in ("localhost:5000/x" + digest, "foo:5000/x", "[::1]:5000/x", "[2001:db8::1]/x:tag"):
            self.folder = ocphelp.cluster_dir(self)
            self.annotate(bad)
            self.fails()

    def test_image_re_single_label_and_ipv6_hosts(self):
        for text in ("localhost:5000/x@sha256:" + "a" * 64, "foo:5000/x", "[::1]:5000/x", "[::1]/x"):
            self.assertEqual(oc.IMAGE_RE.search(text).group(0), text)
        # The implicit docker.io form stays out, so ordinary a/b text is not flagged.
        for text in ("evil/x:tag", "a/b", "https://", "see a/b and c/d"):
            match = oc.IMAGE_RE.search(text)
            self.assertIsNone(match, text)

    def test_wide_net_refuses_prefix_tricks_and_dot_segments(self):
        for bad in ("%s/ocp-evil/x" % REG, "10.77.0.140:50000/ocp/x", "%s/ocp/../x" % REG, "%s/ocp/./x" % REG,
                    "%s/ocp//x" % REG, "%s/ocp/x/" % REG):
            self.folder = ocphelp.cluster_dir(self)
            self.annotate(bad)
            self.fails()
        self.folder = ocphelp.cluster_dir(self)
        self.annotate("%s/ocp/fine/x@sha256:%s" % (REG, "a" * 64))   # a good one still passes
        self.run_check()

    def test_the_cluster_files_need_an_idms_and_a_catalog(self):
        for name in ("idms-oc-mirror.yaml",):
            os.remove(os.path.join(self.folder, name))
        self.fails("OCP_PLAN_MISMATCH")
        self.folder = ocphelp.cluster_dir(self)
        os.remove(os.path.join(self.folder, self.CS))
        self.run_check()   # a ClusterCatalog alone is enough
        os.remove(os.path.join(self.folder, self.CC))
        self.fails("OCP_CATALOG_MISMATCH")

    def test_a_file_of_empty_documents_is_not_counted(self):
        self.write("idms-oc-mirror.yaml", "---\n---\n")
        self.fails("OCP_PLAN_MISMATCH")
        self.folder = ocphelp.cluster_dir(self)
        self.write("itms-oc-mirror.yaml", "---\n")
        self.assertEqual(len(self.run_check().files), 3)

    def test_a_deeply_nested_file_fails_with_a_code(self):
        self.write("cs-deep.yaml", "kind: CatalogSource\nnote: " + "[" * 3000 + "]" * 3000 + "\n")
        self.fails()

    def test_a_deeply_nested_value_in_a_loaded_document_fails_with_a_code(self):
        path = os.path.join(self.folder, self.CS)
        with open(path, encoding="utf-8") as fh:
            docs = list(yaml.safe_load_all(fh))
        deep = "x"
        for _ in range(3000):
            deep = [deep]
        docs[0]["spec"]["deep"] = deep
        # Run the scan on the objects themselves, since the dumper can't write them.
        with self.assertRaises(oc.OcpError) as ctx:
            oc._wide_net(self.CS, docs[0], "CatalogSource", REG, self.images)
        self.assertEqual(ctx.exception.code, "OCP_FOREIGN_MIRROR")

    def test_source_prefix_ends_at_a_segment_boundary(self):
        self.run_check()   # registry.redhat.io/compliance passes on the fixture

        def source(value):
            self.folder = ocphelp.cluster_dir(self)

            def change(docs):
                docs[0]["spec"]["imageDigestMirrors"][0]["source"] = value
            edit_docs(self, self.folder, "idms-oc-mirror.yaml", change)

        source("registry.redhat.io/compliance/openshift-file-integrity-operator-bundle")   # a full repo is a prefix
        self.run_check()
        for bad in ("registry.redhat.io/compl", "quay.io/compliance", "registry.redhat.io/nothing",
                    "registry.access.redhat.com/compliance", "registry.redhat.io", "registry.redhat.io/",
                    "registry.redhat.io/compliance/"):
            source(bad)
            self.fails()

    def test_image_re_matches_registry_references_only(self):
        for text in ("quay.io/x@sha256:" + "a" * 64, "10.77.0.140:5000/ocp/a/b:tag", "registry.redhat.io/compliance"):
            self.assertEqual(oc.IMAGE_RE.search(text).group(0), text)
        for text in ("openshift-marketplace", "Monday, 30-Nov-26 14:35:02 UTC",
                     "4.22.0-202611031655.p2.g7860a5e.assembly.stream.el9-7860a5e"):
            self.assertIsNone(oc.IMAGE_RE.search(text), text)
        # The fixture's own oc-mirror_version value is one of those.
        self.assertIn("oc-mirror_version: 4.22.0-", ocphelp.fixture_text("cluster-resources/idms-oc-mirror.yaml"))

    def test_api_version_is_not_an_image(self):
        self.assertIsNotNone(oc.IMAGE_RE.search("config.openshift.io/v1"))   # the net is wide on purpose
        self.run_check()   # and the fixture's apiVersion values still pass

        def change(docs):
            docs[0]["metadata"]["annotations"]["note"] = "config.openshift.io/v1"
        edit_docs(self, self.folder, "idms-oc-mirror.yaml", change)
        self.fails()

    def test_an_image_in_api_version_or_kind_does_not_hide(self):
        def change(docs):
            docs[0]["apiVersion"] = "quay.io/x@sha256:" + "a" * 64
        edit_docs(self, self.folder, "idms-oc-mirror.yaml", change)
        self.fails()

    def test_unknown_cluster_file_fails(self):
        self.write("extra.yaml", "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: x\n")
        self.assertIn("extra.yaml", self.fails().message)

    def test_unknown_kind_fails(self):
        self.write("updateService.yaml",
                   "apiVersion: updateservice.operator.openshift.io/v1\nkind: UpdateService\nmetadata:\n  name: x\n")
        self.assertIn("updateService.yaml", self.fails().message)
        self.write("cs-other.yaml", "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: x\n")
        os.remove(os.path.join(self.folder, "updateService.yaml"))
        self.assertIn("cs-other.yaml", self.fails().message)

    def test_a_kind_must_fit_its_file_name(self):
        path = os.path.join(self.folder, "cs-redhat-operator-index-sha256-ab60b.yaml")
        os.replace(path, os.path.join(self.folder, "idms-other.yaml"))
        self.fails()

    def test_signatures_folder_fails(self):
        os.mkdir(os.path.join(self.folder, "signatures"))
        self.assertIn("signatures", self.fails().message)

    def test_an_empty_folder_or_a_bad_yaml_file_fails(self):
        self.write("cs-bad.yaml", "a: [unclosed\n")
        self.assertIn("cs-bad.yaml", self.fails().message)
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty, True)
        self.folder = empty
        self.fails("OCP_PLAN_MISMATCH")

    def set_catalog_ref(self, value, name="cs-redhat-operator-index-sha256-ab60b.yaml"):
        def change(docs):
            docs[0]["spec"]["image"] = value
        edit_docs(self, self.folder, name, change)

    def test_catalogsource_by_digest_must_be_the_rebuilt_one(self):
        repo = "%s/ocp/%s" % (REG, CATALOG)
        self.set_catalog_ref("%s@%s" % (repo, self.f["rebuilt"]))
        report = self.run_check()
        self.assertEqual(len(report.catalog_tags), 1)   # only the ClusterCatalog names a tag now
        self.set_catalog_ref("%s@%s" % (repo, OTHER_DIGEST))
        self.fails("OCP_CATALOG_MISMATCH")
        self.set_catalog_ref("%s@%s" % (repo, self.f["pinned"]))
        self.fails("OCP_CATALOG_MISMATCH")

    def test_catalogsource_tag_must_be_the_rebuilt_tag(self):
        repo = "%s/ocp/%s" % (REG, CATALOG)
        tag = ocphelp.facts()["rebuilt_catalog_tag"]
        for bad in ("%s:%s0" % (repo, tag[:-1]), "%s:latest" % repo, "%s/ocp/redhat/other:%s" % (REG, tag),
                    "quay.io/%s:%s" % (CATALOG, tag), "10.77.0.141:5000/ocp/%s:%s" % (CATALOG, tag),
                    "%s/other/%s:%s" % (REG, CATALOG, tag), repo, "%s:%s@%s" % (repo, "latest", self.f["rebuilt"])):
            self.folder = ocphelp.cluster_dir(self)
            self.set_catalog_ref(bad)
            self.fails("OCP_CATALOG_MISMATCH")

    def test_cluster_catalog_ref_is_checked_too(self):
        def change(docs):
            docs[0]["spec"]["source"]["image"]["ref"] = "%s/ocp/%s:latest" % (REG, CATALOG)
        edit_docs(self, self.folder, "cc-redhat-operator-index-sha256-ab60b.yaml", change)
        self.fails("OCP_CATALOG_MISMATCH")

    def test_catalog_tag_is_returned_for_resolving(self):
        tag = ocphelp.facts()["rebuilt_catalog_tag"]
        self.set_catalog_ref("%s/ocp/%s:%s" % (REG, CATALOG, tag))
        self.assertIn(("ocp/" + CATALOG, tag), self.run_check().catalog_tags)

    def test_itms_does_not_feed_mirror_path(self):
        self.write("itms-oc-mirror.yaml", (
            "apiVersion: config.openshift.io/v1\nkind: ImageTagMirrorSet\nmetadata:\n  name: itms-generic-0\n"
            "spec:\n  imageTagMirrors:\n  - mirrors:\n    - %s/ocp/ubi10\n    source: registry.access.redhat.com/ubi10\n"
            % REG))
        report = self.run_check()
        self.assertEqual(report.tag_mirrors, {"registry.access.redhat.com/ubi10": ["%s/ocp/ubi10" % REG]})
        self.assertEqual(len(report.files), 4)
        self.assertEqual(report.mirrors["registry.access.redhat.com/ubi10"], ["%s/ocp/ubi10" % REG])
        # A tag mirror with a bad source or mirror fails like an IDMS one.
        self.write("itms-oc-mirror.yaml", (
            "apiVersion: config.openshift.io/v1\nkind: ImageTagMirrorSet\nmetadata:\n  name: itms-generic-0\n"
            "spec:\n  imageTagMirrors:\n  - mirrors:\n    - quay.io/ubi10\n    source: registry.access.redhat.com/ubi10\n"))
        self.fails()

    def test_an_empty_yaml_document_is_skipped(self):
        path = os.path.join(self.folder, "idms-oc-mirror.yaml")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text + "---\n")
        self.assertEqual(len(self.run_check().files), 3)


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.f = bundle()
        self.isc = ocphelp.fixture_text("isc.yaml")
        self.catalog = ocphelp.fixture_text("catalog.json")

    def plan(self, texts=None, isc=None, imgs=None):
        return oc.plan_images(isc or self.isc, [self.catalog] if texts is None else texts, imgs or images(),
                              self.f["pinned"], self.f["rebuilt"])

    def objects(self):
        decoder, i, out = json.JSONDecoder(), 0, []
        while True:
            while i < len(self.catalog) and self.catalog[i].isspace():
                i += 1
            if i >= len(self.catalog):
                return out
            obj, i = decoder.raw_decode(self.catalog, i)
            out.append(obj)

    def test_isc_readers(self):
        self.assertEqual(oc.isc_packages(self.isc), ["file-integrity-operator"])
        self.assertEqual(oc.isc_additional(self.isc), [(
            "ubi10/ubi-minimal", "sha256:d63890a635f8f19177bce1775f74f587a47f4456844f1392456c4e3673a48753")])

    def test_plan_images_equals_images_txt_with_the_rebuilt_catalog(self):
        got = self.plan()
        self.assertEqual(len(got), 4)
        self.assertEqual(got, sorted(expected()))
        self.assertIn((CATALOG, self.f["rebuilt"]), got)

    def test_plan_images_extra_related_image_fails(self):
        bundle_obj = copy.deepcopy([o for o in self.objects() if o["schema"] == "olm.bundle"][0])
        bundle_obj["relatedImages"].append({"name": "x", "image": "registry.redhat.io/evil/x@sha256:" + "ab" * 32})
        with self.assertRaises(oc.OcpError) as ctx:
            self.plan([self.catalog + json.dumps(bundle_obj)])
        self.assertEqual(ctx.exception.code, "OCP_PLAN_MISMATCH")
        self.assertIn("evil/x", ctx.exception.message)

    def test_plan_images_refuses_a_related_image_with_no_digest(self):
        bundle_obj = copy.deepcopy([o for o in self.objects() if o["schema"] == "olm.bundle"][0])
        bundle_obj["relatedImages"].append({"name": "x", "image": "registry.redhat.io/evil/x:latest"})
        with self.assertRaises(oc.OcpError) as ctx:
            self.plan([json.dumps(bundle_obj)])
        self.assertEqual(ctx.exception.code, "OCP_PLAN_MISMATCH")

    def test_plan_images_missing_image_fails(self):
        imgs = images() + [("registry.redhat.io", "evil/y", "sha256:" + "cd" * 32)]
        with self.assertRaises(oc.OcpError) as ctx:
            self.plan(imgs=imgs)
        self.assertEqual(ctx.exception.code, "OCP_PLAN_MISMATCH")

    def test_plan_images_ignores_other_packages(self):
        other = copy.deepcopy([o for o in self.objects() if o["schema"] == "olm.bundle"][0])
        other["package"] = "another-operator"
        other["image"] = "registry.redhat.io/another/bundle@sha256:" + "ab" * 32
        other["relatedImages"] = [{"name": "o", "image": other["image"]}]
        self.assertEqual(self.plan([self.catalog + "\n" + json.dumps(other)]), self.plan())

    def test_plan_images_joins_several_catalog_files(self):
        objs = self.objects()
        first = "\n".join(json.dumps(o) for o in objs[:2])
        second = "\n".join(json.dumps(o) for o in objs[2:])
        self.assertEqual(self.plan([first, second]), self.plan())
        self.assertEqual(len(self.plan([first, second])), 4)

    def test_plan_images_skips_a_bundle_whose_package_is_not_a_string(self):
        other = copy.deepcopy([o for o in self.objects() if o["schema"] == "olm.bundle"][0])
        for bad in ([], {}, None, 5):
            other["package"] = bad
            self.assertEqual(self.plan([self.catalog + "\n" + json.dumps(other)]), self.plan())

    def test_plan_images_refuses_bad_json(self):
        with self.assertRaises(oc.OcpError) as ctx:
            self.plan(["{not json"])
        self.assertEqual(ctx.exception.code, "OCP_PLAN_MISMATCH")


class MirrorPathTests(unittest.TestCase):
    def test_mirror_path_uses_the_longest_source(self):
        mirrors = {"registry.redhat.io/compliance": ["%s/ocp/compliance" % REG],
                   "registry.redhat.io/compliance/x": ["%s/ocp/special/x" % REG]}
        self.assertEqual(oc.mirror_path(mirrors, "registry.redhat.io", "compliance/x", REG), "ocp/special/x")
        self.assertEqual(oc.mirror_path(mirrors, "registry.redhat.io", "compliance/x/deep", REG), "ocp/special/x/deep")
        self.assertEqual(oc.mirror_path(mirrors, "registry.redhat.io", "compliance/y", REG), "ocp/compliance/y")

    def test_mirror_path_matches_whole_segments_and_the_host(self):
        mirrors = {"registry.redhat.io/compliance": ["%s/ocp/compliance" % REG]}
        for host, path in (("registry.redhat.io", "compliance-x/y"), ("registry.access.redhat.com", "compliance/y"),
                           ("registry.redhat.io", "other/y")):
            with self.assertRaises(oc.OcpError) as ctx:
                oc.mirror_path(mirrors, host, path, REG)
            self.assertEqual(ctx.exception.code, "OCP_FOREIGN_MIRROR")

    def test_mirror_path_refuses_a_mirror_outside_the_registry(self):
        with self.assertRaises(oc.OcpError) as ctx:
            oc.mirror_path({"registry.redhat.io/c": ["quay.io/c"]}, "registry.redhat.io", "c/y", REG)
        self.assertEqual(ctx.exception.code, "OCP_FOREIGN_MIRROR")

    def test_mirror_path_on_the_fixture(self):
        folder = ocphelp.cluster_dir(self)
        f = bundle()
        report = oc.check_cluster_files(folder, REG, images(), f["pinned"], f["rebuilt"])
        self.assertEqual(oc.mirror_path(report.mirrors, "registry.redhat.io",
                                        "compliance/openshift-file-integrity-operator-bundle", REG),
                         "ocp/compliance/openshift-file-integrity-operator-bundle")


class ForeignHostTests(unittest.TestCase):
    ALLOWED = REG
    CLEAN = (b"copying docker://registry.redhat.io/x and docker://127.0.0.1:55000/x\n"
             b"push docker://10.77.0.140:5000/ocp/x and docker://localhost:8080/y and docker://[::1]:9/z\n")
    FOREIGN = (b"GET https://registry.redhat.io/v2/\n", b"docker://quay.io/x\n", b"docker://registry.redhat.io:443/x\n",
               b"docker://10.77.0.141:5000/x\n", b"docker://user:pw@evil.example.com/x\n")

    def test_foreign_hosts_allows_red_hat_image_names_and_the_cache(self):
        for log in (b"docker://registry.redhat.io/x", b"docker://127.0.0.1:55000/x", b"docker://10.77.0.140:5000/x",
                    b"docker://registry.access.redhat.com/ubi10/ubi-minimal", self.CLEAN):
            self.assertEqual(oc.foreign_hosts(log, self.ALLOWED), set(), log)

    def test_foreign_hosts_names_https_red_hat_urls_and_other_hosts(self):
        self.assertEqual(oc.foreign_hosts(b"https://registry.redhat.io/v2/", self.ALLOWED), {"registry.redhat.io"})
        self.assertEqual(oc.foreign_hosts(b"docker://quay.io/x", self.ALLOWED), {"quay.io"})

    def test_foreign_hosts_agrees_with_ocp_archive(self):
        if not os.path.isdir(RELEASE_BIN):
            self.skipTest("lab/seed/release/bin is not beside lab/import-station in this copy of the tree")
        try:
            with loaded_from(RELEASE_BIN, "ocp_archive") as archive:
                self.assertEqual(oc.HOST_RE.pattern, archive.HOST_RE.pattern)
                self.assertEqual(oc.LOCAL_HOSTS, archive.LOCAL_HOSTS)
                self.assertEqual(oc.SOURCES, archive.SOURCES)
                for log in (self.CLEAN,) + self.FOREIGN:
                    self.assertEqual(oc.foreign_hosts(log, self.ALLOWED), archive.foreign_hosts(log, self.ALLOWED), log)
        except ImportError as err:
            self.skipTest("ocp_archive could not be imported here (%s)" % err)


class CliTests(unittest.TestCase):
    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = oc.main(list(argv))
        return code, out.getvalue()

    def test_cli_ok_and_error_exit_codes(self):
        f = bundle()
        folder = ocphelp.cluster_dir(self)
        args = ("cluster-files", folder, REG, ocphelp.fixture_path("images.txt"), f["pinned"], f["rebuilt"])
        code, out = self.run_main(*args)
        self.assertEqual((code, out.strip()), (0, "OK 3 files"))
        with open(os.path.join(folder, "idms-oc-mirror.yaml"), "a", encoding="utf-8") as fh:
            fh.write("---\napiVersion: config.openshift.io/v1\nkind: ImageDigestMirrorSet\nmetadata:\n  name: x\n"
                     "spec:\n  imageDigestMirrors:\n  - mirrors:\n    - quay.io/x\n    source: registry.redhat.io/compliance\n")
        code, out = self.run_main(*args)
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("OCP_FOREIGN_MIRROR "), out)
        self.assertIn("idms-oc-mirror.yaml", out)

    def test_cli_missing_folder_gives_a_code_line(self):
        f = bundle()
        code, out = self.run_main("cluster-files", "/no/such/folder", REG, ocphelp.fixture_path("images.txt"),
                                  f["pinned"], f["rebuilt"])
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("OCP_PLAN_MISMATCH "), out)

    def test_cli_unreadable_images_file_and_bad_usage(self):
        f = bundle()
        folder = ocphelp.cluster_dir(self)
        code, out = self.run_main("cluster-files", folder, REG, os.path.join(folder, "missing.txt"), f["pinned"], f["rebuilt"])
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("OCP_PLAN_MISMATCH "), out)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(oc.main(["nope"]), 2)


if __name__ == "__main__":
    unittest.main()
