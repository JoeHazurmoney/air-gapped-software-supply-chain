"""Tests for bin/bundle_manifest.py (story P1-F6-S2).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

`test_sha256sum_reads_it` runs the real `sha256sum`, which the release-tools image has.
"""
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import bundle_manifest as bm  # noqa: E402
import lockfile  # noqa: E402

H1, H2, H3, H4 = ("%064x" % n for n in (1, 2, 3, 4))
COMMIT = "a" * 40

LOCK = {
    "schema_version": 1,
    "system": "target-a",
    "manifest_sha256": "b" * 64,
    "catalog_commit": "c" * 40,
    "approved_index_commit": "d" * 40,
    "entries": [
        {"catalog": "almalinux-10-baseos", "ecosystem": "rpm", "mode": "channel", "state": "current"},
        {"catalog": "almalinux-bootc-10.3", "ecosystem": "oci", "mode": "pinned", "pinned": "10.3",
         "state": "current"},
        {"catalog": "ansible-community-general", "ecosystem": "raw", "mode": "pinned", "pinned": "14.0.1",
         "state": "held"},
    ],
}
BUNDLE = {"name": "target-a-2026.12-1", "target": "target-a", "created": "2026-12-05T03:04:05Z",
          "lock_commit": COMMIT, "pipeline_url": "https://gitlab.example/release/-/pipelines/7"}
FILES = [
    {"catalog": "almalinux-10-baseos", "bundle_path": "repos/almalinux-10-baseos/Packages/a-1.rpm",
     "sha256": H1, "size": 100, "record": "vetting/%s.json" % H1},
    {"catalog": "almalinux-bootc-10.3", "bundle_path": "images/almalinux-bootc-10.3/0123456789abcdef.oci-archive.tar",
     "sha256": H2, "size": 2000, "record": "vetting/%s.json" % H2, "store_name": "almalinux-bootc-10.3"},
    {"catalog": "ansible-community-general", "bundle_path": "raw/ansible-community-general/x.tar.gz",
     "sha256": H3, "size": 30, "record": "vetting/%s.json" % H3},
]
PROOFS = [
    {"name": "dnf-read-almalinux-10-baseos", "result": "pass", "file": "proofs/dnf-read-almalinux-10-baseos.txt"},
    {"name": "closure-almalinux-bootc-10.3-0123456789abcdef", "result": "pass",
     "file": "proofs/closure-almalinux-bootc-10.3-0123456789abcdef.txt"},
]
TOOLS = {"createrepo_c": "1.1.2", "dnf": "4.20.0", "skopeo": "1.18.1"}


def make(**over):
    args = {"bundle": BUNDLE, "lock": LOCK, "files": FILES, "proofs": PROOFS, "tools": TOOLS}
    args.update(over)
    return bm.build(args["bundle"], args["lock"], args["files"], args["proofs"], args["tools"])


class BuildTests(unittest.TestCase):
    def test_doc_validates(self):
        doc = make()
        bm.validate(doc)
        self.assertEqual(doc["schema_version"], 1)
        self.assertEqual(doc["bundle"]["name"], "target-a-2026.12-1")
        self.assertEqual(doc["totals"], {"files": 3, "bytes": 2130})
        self.assertEqual(doc["source"]["lock_commit"], COMMIT)
        self.assertEqual(doc["source"]["catalog_commit"], "c" * 40)
        self.assertRegex(doc["source"]["lock_sha256"], r"^[0-9a-f]{64}$")
        json.dumps(doc)  # plain data only

    def test_lock_sha256_is_of_the_committed_bytes_when_given(self):
        crlf = lockfile.dump(LOCK).replace("\n", "\r\n").encode("utf-8")
        doc = bm.build(BUNDLE, LOCK, FILES, PROOFS, TOOLS, lock_bytes=crlf)
        self.assertEqual(doc["source"]["lock_sha256"], hashlib.sha256(crlf).hexdigest())
        self.assertNotEqual(doc["source"]["lock_sha256"], make()["source"]["lock_sha256"])

    def test_inputs_are_not_changed(self):
        before = copy.deepcopy((BUNDLE, LOCK, FILES, PROOFS, TOOLS))
        make()
        self.assertEqual((BUNDLE, LOCK, FILES, PROOFS, TOOLS), before)

    def test_missing_field_fails_schema(self):
        for path in (("schema_version",), ("bundle",), ("source",), ("totals",), ("bundle", "name"),
                     ("source", "lock_commit"), ("tools", "dnf"), ("proofs", 0, "result"),
                     ("entries", 0, "catalog"), ("entries", 0, "state"),
                     ("entries", 0, "files", 0, "sha256"), ("entries", 0, "files", 0, "record")):
            with self.subTest(path=path):
                doc = make()
                node = doc
                for key in path[:-1]:
                    node = node[key]
                del node[path[-1]]
                with self.assertRaises(bm.ManifestError):
                    bm.validate(doc)

    def test_extra_field_and_bad_values_fail_schema(self):
        def bad(change):
            doc = make()
            change(doc)
            with self.assertRaises(bm.ManifestError):
                bm.validate(doc)
        bad(lambda d: d.update(product_id="x"))
        bad(lambda d: d["entries"][0].update(product_id="x"))
        bad(lambda d: d.update(schema_version=2))
        bad(lambda d: d["bundle"].update(created="yesterday"))
        bad(lambda d: d["entries"][0]["files"][0].update(sha256="abc"))
        bad(lambda d: d["entries"][0]["files"][0].update(bundle_path="../etc/passwd"))
        bad(lambda d: d["entries"][0]["files"][0].update(bundle_path="/abs"))
        bad(lambda d: d["entries"][0].update(state="gone"))
        bad(lambda d: d["proofs"][0].update(result="maybe"))
        bad(lambda d: d["entries"][0]["files"][0].update(size=-1))

    def test_entries_use_catalog_and_version(self):
        doc = make()
        self.assertEqual([e["catalog"] for e in doc["entries"]],
                         ["almalinux-10-baseos", "almalinux-bootc-10.3", "ansible-community-general"])
        self.assertIsNone(doc["entries"][0]["version"])
        self.assertEqual(doc["entries"][0]["mode"], "channel")
        self.assertEqual(doc["entries"][1]["version"], "10.3")
        self.assertEqual(doc["entries"][2]["version"], "14.0.1")
        self.assertEqual(doc["entries"][2]["state"], "held")
        self.assertNotIn("product_id", json.dumps(doc))

    def test_entry_without_files_is_kept(self):
        doc = make(files=FILES[:1])
        self.assertEqual(len(doc["entries"]), 3)
        self.assertEqual(doc["entries"][1]["files"], [])
        bm.validate(doc)

    def test_file_fields(self):
        f = make()["entries"][0]["files"][0]
        self.assertEqual(f, {"bundle_path": "repos/almalinux-10-baseos/Packages/a-1.rpm", "sha256": H1,
                             "size": 100, "record": "vetting/%s.json" % H1})

    def test_image_files_carry_store_name(self):
        doc = make()
        image = doc["entries"][1]["files"][0]
        self.assertEqual(image["store_name"], "almalinux-bootc-10.3")
        self.assertNotIn("store_name", doc["entries"][0]["files"][0])
        # The schema insists on it for anything under images/.
        del image["store_name"]
        with self.assertRaises(bm.ManifestError):
            bm.validate(doc)

    def test_file_for_a_catalog_not_in_the_lock_is_refused(self):
        extra = FILES + [dict(FILES[0], catalog="grype", bundle_path="raw/grype/g.tgz")]
        with self.assertRaises(ValueError):
            make(files=extra)

    def test_duplicate_bundle_path_is_refused(self):
        with self.assertRaises(ValueError):
            make(files=FILES + [dict(FILES[0], sha256=H4)])


CATALOG_DIGEST = "sha256:" + "5" * 64
REBUILT_DIGEST = "sha256:" + "6" * 64
OCP_LOCK = copy.deepcopy(LOCK)
OCP_LOCK["entries"].append(
    {"catalog": "ocp-operators", "ecosystem": "ocp", "mode": "pinned", "pinned": "sha256:" + "7" * 64,
     "state": "current", "ocp": {"set_json": {"repo": "approved-raw", "path": "sha256/ab/set.json"}}})
OCP_FILES = FILES + [
    {"catalog": "ocp-operators", "bundle_path": "ocp/ocp-operators/mirror_000001.tar", "sha256": H4, "size": 9},
    {"catalog": "ocp-operators", "bundle_path": "ocp/ocp-operators/isc.yaml", "sha256": H4, "size": 1},
]
OCP_INFO = {"ocp-operators": {"namespace": "ocp/5a6192d2c311-r1", "catalog_digest": CATALOG_DIGEST,
                              "rebuilt_catalog_digest": REBUILT_DIGEST, "image_count": 12,
                              "records": ["vetting/%s.json" % H4]}}
OCP_TOOLS = dict(TOOLS, oc_mirror="4.20.0")


def make_ocp(**over):
    args = {"files": OCP_FILES, "tools": OCP_TOOLS, "ocp": OCP_INFO}
    args.update(over)
    return bm.build(BUNDLE, OCP_LOCK, args["files"], PROOFS, args["tools"], ocp=args["ocp"])


class OcpTests(unittest.TestCase):
    def test_ocp_entry_validates(self):
        doc = make_ocp()
        bm.validate(doc)
        entry = doc["entries"][3]
        self.assertEqual(entry["ocp"]["set_json"], {"repo": "approved-raw", "path": "sha256/ab/set.json"})
        self.assertEqual(entry["ocp"]["catalog_digest"], CATALOG_DIGEST)
        self.assertNotIn("ocp", doc["entries"][0])
        self.assertEqual(doc["tools"]["oc_mirror"], "4.20.0")

    def test_ocp_file_without_record_validates(self):
        doc = make_ocp()
        for f in doc["entries"][3]["files"]:
            self.assertNotIn("record", f)
        bm.validate(doc)

    def test_a_row_outside_ocp_still_needs_a_record(self):
        doc = make_ocp()
        del doc["entries"][0]["files"][0]["record"]
        with self.assertRaises(bm.ManifestError):
            bm.validate(doc)

    def test_gpg_key_row_needs_no_record_but_other_raw_rows_do(self):
        key = {"catalog": "almalinux-10-baseos", "bundle_path": "raw/gpg-keys/almalinux-10-baseos.asc",
               "sha256": H4, "size": 7}
        doc = make(files=FILES + [key])
        bm.validate(doc)
        other = dict(key, bundle_path="raw/other/almalinux-10-baseos.asc")
        with self.assertRaises(bm.ManifestError):
            bm.validate(make(files=FILES + [other]))

    def test_ocp_entry_needs_oc_mirror(self):
        doc = make_ocp(tools=TOOLS)
        with self.assertRaisesRegex(bm.ManifestError, "oc_mirror"):
            bm.validate(doc)
        # Without an ocp entry the tool is optional.
        bm.validate(make(tools=OCP_TOOLS))

    def test_bad_ocp_values_fail(self):
        def bad(change):
            doc = make_ocp()
            change(doc["entries"][3]["ocp"])
            with self.assertRaises(bm.ManifestError):
                bm.validate(doc)
        bad(lambda o: o.update(namespace="ocp/xyz"))
        bad(lambda o: o.update(namespace="5a6192d2c311"))
        bad(lambda o: o.update(namespace="ocp/5a6192d2c311-r"))
        bad(lambda o: o.update(catalog_digest="5" * 64))
        bad(lambda o: o.update(rebuilt_catalog_digest="sha256:abc"))
        bad(lambda o: o.update(image_count=0))
        bad(lambda o: o.update(records=[]))
        bad(lambda o: o.update(records=["x.json"]))
        bad(lambda o: o.update(extra="x"))
        bad(lambda o: o["set_json"].update(extra="x"))
        bad(lambda o: o.pop("rebuilt_catalog_digest"))
        bad(lambda o: o.pop("set_json"))

    def test_namespace_without_revision_is_fine(self):
        doc = make_ocp()
        doc["entries"][3]["ocp"]["namespace"] = "ocp/5a6192d2c311"
        bm.validate(doc)

    def test_ocp_for_a_catalog_not_in_the_lock_is_refused(self):
        with self.assertRaises(ValueError):
            make_ocp(ocp={"grype": OCP_INFO["ocp-operators"]})

    def test_views_show_the_catalog_digest(self):
        doc = make_ocp()
        for view in (bm.render_md(doc), bm.render_html(doc)):
            self.assertIn(CATALOG_DIGEST, view)
            self.assertIn(REBUILT_DIGEST, view)
            self.assertIn("ocp/5a6192d2c311-r1", view)
            self.assertIn("12", view)
            self.assertIn("ocp/ocp-operators/isc.yaml", view)

    def test_views_escape_the_ocp_block(self):
        doc = make_ocp()
        doc["entries"][3]["ocp"]["namespace"] = "<script>x</script>"
        html = bm.render_html(doc)
        self.assertNotIn("<script", html.lower())
        self.assertIn("&lt;script&gt;x&lt;/script&gt;", html)
        self.assertNotIn("<script", bm.render_md(doc).lower())


class SumsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        for rel, data in (("bundle-manifest.json", b"{}"), ("repos/a/Packages/p 1.rpm", b"rpm bytes"),
                          ("raw/b/x.tgz", b"tgz"), ("vetting/%s.json" % H1, b"{}"), ("empty", b"")):
            path = os.path.join(self.root, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(data)

    def test_manifest_covers_every_file_but_itself(self):
        text = bm.write_sums(self.root)
        with open(os.path.join(self.root, "BUNDLE-MANIFEST"), encoding="utf-8", newline="") as fh:
            self.assertEqual(fh.read(), text)
        lines = text.splitlines()
        self.assertTrue(text.endswith("\n"))
        paths = [l[66:] for l in lines]
        self.assertEqual(paths, sorted(paths))
        self.assertEqual(set(paths), {"bundle-manifest.json", "repos/a/Packages/p 1.rpm", "raw/b/x.tgz",
                                      "vetting/%s.json" % H1, "empty"})
        self.assertNotIn("BUNDLE-MANIFEST", paths)
        for line in lines:
            self.assertRegex(line, r"^[0-9a-f]{64}  \S")
        want = hashlib.sha256(b"rpm bytes").hexdigest()
        self.assertIn("%s  repos/a/Packages/p 1.rpm" % want, lines)

    def test_an_extra_list_covers_every_file_but_the_two_lists(self):
        text = bm.write_sums(self.root, "sha384")
        with open(os.path.join(self.root, "BUNDLE-MANIFEST.sha384"), encoding="utf-8", newline="") as fh:
            self.assertEqual(fh.read(), text)
        self.assertFalse(os.path.exists(os.path.join(self.root, "BUNDLE-MANIFEST")))
        lines = text.splitlines()
        paths = [l[98:] for l in lines]
        self.assertEqual(paths, sorted(paths))
        self.assertEqual(set(paths), {"bundle-manifest.json", "repos/a/Packages/p 1.rpm", "raw/b/x.tgz",
                                      "vetting/%s.json" % H1, "empty"})
        for line in lines:
            self.assertRegex(line, r"^[0-9a-f]{96}  \S")
        want = hashlib.sha384(b"rpm bytes").hexdigest()
        self.assertIn("%s  repos/a/Packages/p 1.rpm" % want, lines)
        # BUNDLE-MANIFEST.sha384 is left out even when BUNDLE-MANIFEST is there already.
        bm.write_sums(self.root)
        self.assertEqual(bm.write_sums(self.root, "sha384"), text)

    @unittest.skipUnless(shutil.which("sha384sum"), "sha384sum is not installed on this host")
    def test_sha384sum_reads_the_extra_list(self):
        bm.write_sums(self.root, "sha384")
        done = subprocess.run(["sha384sum", "-c", "--strict", "--quiet", "BUNDLE-MANIFEST.sha384"],
                              cwd=self.root, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_sha256_list_names_the_extra_list(self):
        bm.write_sums(self.root, "sha384")
        text = bm.write_sums(self.root)
        with open(os.path.join(self.root, "BUNDLE-MANIFEST.sha384"), "rb") as fh:
            want = hashlib.sha256(fh.read()).hexdigest()
        self.assertIn("%s  BUNDLE-MANIFEST.sha384" % want, text.splitlines())
        self.assertNotIn("  BUNDLE-MANIFEST\n", text)

    def test_an_extra_list_skips_every_manifest_file(self):
        bm.write_sums(self.root, "sha512")
        text = bm.write_sums(self.root, "sha384")
        self.assertNotIn("BUNDLE-MANIFEST", text)
        self.assertEqual([l[98:] for l in text.splitlines()],
                         [l[130:] for l in bm.write_sums(self.root, "sha512").splitlines()])

    def test_an_unknown_algorithm_is_refused(self):
        with self.assertRaises(ValueError):
            bm.write_sums(self.root, "md5")

    def test_a_second_run_gives_the_same_text(self):
        first = bm.write_sums(self.root)
        self.assertEqual(bm.write_sums(self.root), first)

    def test_sha256sum_reads_it(self):
        bm.write_sums(self.root)
        done = subprocess.run(["sha256sum", "-c", "BUNDLE-MANIFEST"], cwd=self.root,
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        with open(os.path.join(self.root, "raw", "b", "x.tgz"), "ab") as fh:
            fh.write(b"!")
        done = subprocess.run(["sha256sum", "-c", "BUNDLE-MANIFEST"], cwd=self.root,
                              capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)

    def test_a_name_sha256sum_would_have_to_escape_is_refused(self):
        with open(os.path.join(self.root, "bad\\name"), "wb") as fh:
            fh.write(b"x")
        with self.assertRaises(ValueError):
            bm.write_sums(self.root)


class ViewTests(unittest.TestCase):
    def evil(self):
        doc = make()
        doc["entries"][0]["catalog"] = "<script>alert(1)</script>&x"
        doc["entries"][0]["files"][0]["bundle_path"] = "repos/<img src=x onerror=y>/a.rpm"
        doc["bundle"]["name"] = "n<b>ame"
        doc["proofs"][0]["name"] = "<i>proof</i>"
        return doc

    def test_html_escapes_names(self):
        html = bm.render_html(self.evil())
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;&amp;x", html)
        self.assertIn("repos/&lt;img src=x onerror=y&gt;/a.rpm", html)
        self.assertIn("n&lt;b&gt;ame", html)
        self.assertNotIn("<img", html)
        self.assertNotIn("<i>proof", html)
        self.assertNotIn("<b>", html)

    def test_html_has_no_script(self):
        html = bm.render_html(make()).lower()
        self.assertNotIn("<script", html)
        self.assertNotIn("javascript:", html)
        self.assertNotIn(" onclick", html)
        self.assertNotIn("http://", html.replace("https://gitlab.example", ""))
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn("<style>", html)

    def test_html_shows_the_content(self):
        html = bm.render_html(make())
        for text in ("target-a-2026.12-1", "almalinux-10-baseos", H2, "dnf-read-almalinux-10-baseos",
                     "pass", "1.1.2", COMMIT, "2,130"):
            self.assertIn(text, html)

    def test_md_has_the_content(self):
        md = bm.render_md(make())
        self.assertTrue(md.startswith("# "))
        for text in ("target-a-2026.12-1", "almalinux-10-baseos", H2, "dnf-read-almalinux-10-baseos",
                     "skopeo", COMMIT):
            self.assertIn(text, md)
        self.assertNotRegex(md, r"\$[a-z_]+")

    def test_md_escapes_table_breaking_text(self):
        doc = make()
        doc["entries"][0]["files"][0]["bundle_path"] = "repos/a|b/x.rpm"
        md = bm.render_md(doc)
        self.assertIn("repos/a\\|b/x.rpm", md)
        self.assertNotIn("a|b", md)
        doc["bundle"]["name"] = "<b>$x"
        md = bm.render_md(doc)
        self.assertNotIn("<b>", md)
        self.assertIn("$x", md)


if __name__ == "__main__":
    unittest.main()
