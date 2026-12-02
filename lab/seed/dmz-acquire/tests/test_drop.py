"""Tests for bin/drop.py's checks (story P1-F2-S5).

    python3 -m unittest discover -s tests -v       # in the acquire project (the pipeline's unit-tests job)

These are pure checks on lists of files and records, so the tests build small
folders and lists here. The schema test also needs
catalog/schema/acquisition-record.schema.json and jsonschema; it skips without them.
"""
import base64
import contextlib
import hashlib
import http.client
import http.server
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import drop as dp  # noqa: E402

SCHEMA = os.environ.get("ACQUIRE_RECORD_SCHEMA") or os.path.join(
    HERE, "..", "..", "..", "..", "catalog", "schema", "acquisition-record.schema.json")
try:
    import jsonschema
except ImportError:   # pragma: no cover
    jsonschema = None

GIB = 1073741824
HEX = "a" * 64


def entry(path, size=1):
    return {"path": path, "sha256": hashlib.sha256(path.encode()).hexdigest(), "size": size}


def write_file(root, rel, data):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)


def code_of(testcase, fn, *args):
    with testcase.assertRaises(dp.DropError) as cm:
        fn(*args)
    return cm.exception.code


class DropIdTest(unittest.TestCase):
    def test_drop_id(self):
        env = {"CI_PIPELINE_IID": "57", "CI_PIPELINE_CREATED_AT": "2026-11-23T21:04:05Z"}
        self.assertEqual(dp.drop_id(env, "rpm"), "drop-20261123-57-rpm")
        for eco in ("oci", "rpm", "raw", "feed", "ocp", "catalog"):
            self.assertEqual(dp.drop_id(env, eco), "drop-20261123-57-" + eco)
        self.assertEqual(dp.ECOS, ("oci", "rpm", "raw", "feed", "ocp", "catalog"))
        env["CI_PIPELINE_CREATED_AT"] = "2026-11-23T23:30:00-02:00"
        self.assertEqual(dp.drop_id(env, "oci"), "drop-20261124-57-oci")
        self.assertEqual(code_of(self, dp.drop_id, {"CI_PIPELINE_CREATED_AT": "2026-11-23T21:04:05Z"}, "oci"),
                         "NO_PIPELINE")
        self.assertEqual(code_of(self, dp.drop_id,
                                 {"CI_PIPELINE_IID": "x", "CI_PIPELINE_CREATED_AT": "2026-11-23T21:04:05Z"}, "oci"),
                         "NO_PIPELINE")
        self.assertEqual(code_of(self, dp.drop_id, {"CI_PIPELINE_IID": "5", "CI_PIPELINE_CREATED_AT": "nope"}, "oci"),
                         "NO_PIPELINE")
        # str.isdigit() accepts these; the gateway does not.
        for iid in ("٥", "²", "5 ", ""):
            self.assertEqual(code_of(self, dp.drop_id,
                                     {"CI_PIPELINE_IID": iid, "CI_PIPELINE_CREATED_AT": "2026-11-23T21:04:05Z"},
                                     "oci"),
                             "NO_PIPELINE", repr(iid))

    def test_drop_id_catalog(self):
        env = {"CI_PIPELINE_IID": "90", "CI_PIPELINE_CREATED_AT": "2026-11-25T01:00:00Z"}
        self.assertEqual(dp.drop_id(env, "catalog"), "drop-20261125-90-catalog")

    def test_drop_id_refuses_bad_eco(self):
        env = {"CI_PIPELINE_IID": "57", "CI_PIPELINE_CREATED_AT": "2026-11-23T21:04:05Z"}
        for eco in ("", "npm", "RPM", "rpm/x", None):
            self.assertEqual(code_of(self, dp.drop_id, env, eco), "BAD_ECO", repr(eco))


class PathTest(unittest.TestCase):
    D = "drop-20261123-57"

    def test_check_path_accepts(self):
        for rel in ("content/rpm/p/packages/libstdc++-14.4.1-5.el10_3.alma.3.x86_64.rpm",
                    "content/rpm/p/packages/avahi-0.9~rc2-3.el10.x86_64.rpm",
                    "content/rpm/p/packages/crontabs-1.11^20190603git9e74f2d-6.el10.noarch.rpm",
                    "content/oci/p--0123456789abcdef/blobs/sha256/" + HEX):
            dp.check_path(self.D, rel)

    def test_check_path_refuses(self):
        for rel in ("a b", "a%2e", ".hidden", "+lead", "a/../b", "a\\b", "a?b", "",
                    "/".join(["s"] * 8)):   # 8 plus the drop ID is 9
            self.assertEqual(code_of(self, dp.check_path, self.D, rel), "BAD_PATH", rel)
        self.assertEqual(code_of(self, dp.check_path, self.D, "content/" + "a" * 121), "NAME_TOO_LONG")
        dp.check_path(self.D, "/".join(["s"] * 7))   # 7 plus the drop ID is 8

    def test_check_path_refuses_bad_drop_id(self):
        for drop in ("", "drop 1", "drop/1", "a" * 121, "drop%2e", ".drop"):
            self.assertEqual(code_of(self, dp.check_path, drop, "content/raw/p/f"), "BAD_PATH", drop)

    def test_regex_matches_gateway(self):
        self.assertIn("[A-Za-z0-9_-][A-Za-z0-9._+~^-]{0,119}", dp.SEGMENT_RE.pattern)
        self.assertEqual(dp.MAX_SEGMENTS, 8)


class ScanTest(unittest.TestCase):
    def test_scan_part(self):
        with tempfile.TemporaryDirectory() as d:
            for rel, data in (("content/rpm/p/packages/a.rpm", b"hello"), ("records/rpm/p--a.rpm.json", b"{}")):
                p = os.path.join(d, *rel.split("/"))
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "wb") as f:
                    f.write(data)
            got = dp.scan_part(d, "rpm")
            self.assertEqual([e["path"] for e in got],
                             ["content/rpm/p/packages/a.rpm", "records/rpm/p--a.rpm.json"])
            self.assertEqual(got[0], {"path": "content/rpm/p/packages/a.rpm",
                                      "sha256": hashlib.sha256(b"hello").hexdigest(), "size": 5})
            self.assertEqual(got[1]["size"], 2)
            os.makedirs(os.path.join(d, "content", "raw"))
            with open(os.path.join(d, "content", "raw", "x"), "wb") as f:
                f.write(b"x")
            self.assertEqual(code_of(self, dp.scan_part, d, "rpm"), "OUTSIDE_PART")

    def test_scan_part_allows_evidence_of_own_eco(self):
        with tempfile.TemporaryDirectory() as d:
            write_file(d, "evidence/oci/p--0123456789abcdef/cosign.pub", b"key")
            got = dp.scan_part(d, "oci")
            self.assertEqual([e["path"] for e in got], ["evidence/oci/p--0123456789abcdef/cosign.pub"])

    def test_scan_part_refuses_other_eco_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            write_file(d, "evidence/rpm/p/gpg-key.asc", b"key")
            self.assertEqual(code_of(self, dp.scan_part, d, "oci"), "OUTSIDE_PART")

    def test_scan_part_empty(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(dp.scan_part(d, "feed"), [])
            self.assertEqual(dp.scan_part(os.path.join(d, "no-such-folder"), "feed"), [])

    def test_load_records(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "records", "raw"))
            with open(os.path.join(d, "records", "raw", "r.json"), "w") as f:
                json.dump({"a": 1}, f)
            es = [entry("content/raw/p/f"), entry("records/raw/r.json")]
            self.assertEqual(dp.load_records(es, d), [{"a": 1}])

    def test_load_records_refuses_malformed(self):
        for data in (b"{not json", b"[1, 2]", b"42", b"\xff\xfe"):
            with tempfile.TemporaryDirectory() as d:
                write_file(d, "records/raw/r.json", data)
                self.assertEqual(code_of(self, dp.load_records, [entry("records/raw/r.json")], d),
                                 "BAD_RECORD", data)


FILE_REC = {"ecosystem": "rpm", "drop_path": "content/rpm/p/packages/a.rpm"}
IMG = "content/oci/p--0123456789abcdef"
IMG_REC = {"ecosystem": "oci", "drop_path": IMG, "product_id": "p",
           "content": [{"digest": "sha256:" + "b" * 64}, {"digest": "sha256:" + "c" * 64}]}


EV_DIR = "evidence/oci/p--0123456789abcdef"
EV_PATH = EV_DIR + "/cosign.pub"
EV_ENTRY = entry(EV_PATH)
EV_REC = {"ecosystem": "evidence", "evidence_for": "oci", "evidence_role": "cosign-key", "product_id": "p",
          "drop_path": EV_PATH, "digest": "sha256:" + EV_ENTRY["sha256"], "size_bytes": EV_ENTRY["size"]}


def image_entries(img=IMG):
    return [entry(img + "/oci-layout"), entry(img + "/index.json"),
            entry(img + "/blobs/sha256/" + "b" * 64), entry(img + "/blobs/sha256/" + "c" * 64)]


OCP_DIR = "content/ocp/x"
OCP_TARS = {"mirror_000001.tar": b"ocp-bytes", "mirror_000002.tar": b"more-ocp-bytes"}


def ocp_rec(tars=OCP_TARS, dpath=OCP_DIR):
    return {"ecosystem": "ocp", "drop_path": dpath,
            "archives": [{"name": n, "sha256": hashlib.sha256(d).hexdigest(), "size_bytes": len(d)}
                         for n, d in sorted(tars.items())]}


def ocp_entries(tars=OCP_TARS, dpath=OCP_DIR):
    return [{"path": dpath + "/" + n, "sha256": hashlib.sha256(d).hexdigest(), "size": len(d)}
            for n, d in sorted(tars.items())]


class OcpArchivesTest(unittest.TestCase):
    def test_ok(self):
        dp.check_coverage(ocp_entries(), [ocp_rec()])

    def test_record_without_archives(self):
        rec = ocp_rec()
        del rec["archives"]
        self.assertEqual(code_of(self, dp.check_coverage, ocp_entries(), [rec]), "ARCHIVES_MISSING")

    def test_archives_empty_or_malformed(self):
        one = ocp_rec()["archives"][0]
        for bad in ([], "x", {}, [5], [dict(one, name="a/b.tar")], [dict(one, name="..")],
                    [dict(one, sha256="nothex")], [dict(one, size_bytes=-1)], [dict(one, size_bytes=True)],
                    [{"name": "mirror_000001.tar"}], [one, dict(one)]):
            rec = dict(ocp_rec(), archives=bad)
            self.assertEqual(code_of(self, dp.check_coverage, ocp_entries(), [rec]), "ARCHIVES_MISSING", bad)

    def test_named_but_absent(self):
        self.assertEqual(code_of(self, dp.check_coverage, ocp_entries()[:1], [ocp_rec()]), "ARCHIVE_MISSING")

    def test_present_but_not_named(self):
        es = ocp_entries() + [{"path": OCP_DIR + "/stray.bin", "sha256": HEX, "size": 1}]
        self.assertEqual(code_of(self, dp.check_coverage, es, [ocp_rec()]), "ARCHIVE_UNLISTED")

    def test_nested_file_is_unlisted(self):
        es = ocp_entries() + [{"path": OCP_DIR + "/sub/mirror_000003.tar", "sha256": HEX, "size": 1}]
        self.assertEqual(code_of(self, dp.check_coverage, es, [ocp_rec()]), "ARCHIVE_UNLISTED")

    def test_hash_or_size_differs(self):
        es = ocp_entries()
        es[0] = dict(es[0], sha256=HEX)
        self.assertEqual(code_of(self, dp.check_coverage, es, [ocp_rec()]), "ARCHIVE_MISMATCH")
        es = ocp_entries()
        es[1] = dict(es[1], size=es[1]["size"] + 1)
        self.assertEqual(code_of(self, dp.check_coverage, es, [ocp_rec()]), "ARCHIVE_MISMATCH")

    def test_error_names_the_file(self):
        with self.assertRaises(dp.DropError) as cm:
            dp.check_coverage(ocp_entries()[:1], [ocp_rec()])
        self.assertIn("mirror_000002.tar", str(cm.exception))

    def test_other_kinds_need_no_archives(self):
        dp.check_coverage([entry("content/raw/q/f.tgz")], [{"ecosystem": "raw", "drop_path": "content/raw/q"}])


class CoverageTest(unittest.TestCase):
    def test_coverage_ok(self):
        es = [entry("content/rpm/p/packages/a.rpm"), entry("records/rpm/p--a.rpm.json")] + image_entries()
        dp.check_coverage(es, [FILE_REC, IMG_REC])

    def test_coverage_refuses_uncovered_file(self):
        es = [entry("content/rpm/p/packages/a.rpm"), entry("content/rpm/p/packages/stray.tmp")]
        self.assertEqual(code_of(self, dp.check_coverage, es, [FILE_REC]), "UNCOVERED_FILE")

    def test_coverage_refuses_doubly_covered(self):
        es = [entry("content/rpm/p/packages/a.rpm")]
        self.assertEqual(code_of(self, dp.check_coverage, es, [FILE_REC, dict(FILE_REC)]),
                         "DOUBLY_COVERED_FILE")
        folder = {"ecosystem": "raw", "drop_path": "content/rpm/p"}
        self.assertEqual(code_of(self, dp.check_coverage, es, [FILE_REC, folder]), "DOUBLY_COVERED_FILE")

    def test_coverage_drop_path_missing(self):
        es = [entry("content/rpm/p/packages/a.rpm")]
        gone = {"ecosystem": "rpm", "drop_path": "content/rpm/p/packages/gone.rpm"}
        self.assertEqual(code_of(self, dp.check_coverage, es, [FILE_REC, gone]), "DROP_PATH_MISSING")

    def test_coverage_no_drop_path(self):
        es = [entry("content/rpm/p/packages/a.rpm")]
        self.assertEqual(code_of(self, dp.check_coverage, es, [FILE_REC, {"ecosystem": "rpm"}]),
                         "NO_DROP_PATH")

    def test_coverage_content_item_without_digest(self):
        for item in ({}, {"digest": ""}, {"digest": 5}, "sha256:x"):
            rec = dict(IMG_REC, content=[item])
            self.assertEqual(code_of(self, dp.check_coverage, image_entries(), [rec]), "BAD_RECORD", item)

    def test_coverage_evidence_ok(self):
        es = image_entries() + [entry(EV_PATH)]
        dp.check_coverage(es, [IMG_REC, EV_REC])

    def test_coverage_uncovered_evidence_file(self):
        es = image_entries() + [entry(EV_PATH), entry(EV_DIR + "/stray.tmp")]
        self.assertEqual(code_of(self, dp.check_coverage, es, [IMG_REC, EV_REC]), "UNCOVERED_FILE")

    def test_coverage_evidence_doubly_covered(self):
        es = image_entries() + [entry(EV_PATH)]
        self.assertEqual(code_of(self, dp.check_coverage, es, [IMG_REC, EV_REC, dict(EV_REC)]),
                         "DOUBLY_COVERED_FILE")

    def test_coverage_evidence_role_must_match_file_name(self):
        es = image_entries() + [entry(EV_PATH)]
        wrong = dict(EV_REC, evidence_role="cosign-signature")
        self.assertEqual(code_of(self, dp.check_coverage, es, [IMG_REC, wrong]), "EVIDENCE_MISMATCH")
        for role in (None, "nope", 5):
            bad = dict(EV_REC, evidence_role=role)
            self.assertEqual(code_of(self, dp.check_coverage, es, [IMG_REC, bad]), "EVIDENCE_MISMATCH", role)

    def test_coverage_evidence_record_must_point_under_evidence(self):
        es = image_entries() + [entry(EV_PATH)]
        bad = dict(EV_REC, drop_path=IMG + "/index.json")
        self.assertEqual(code_of(self, dp.check_coverage, es, [IMG_REC, bad]), "EVIDENCE_MISMATCH")

    def test_coverage_evidence_must_sit_in_its_own_folder(self):
        for path in ("evidence/rpm/p/cosign.pub", EV_DIR + "/x/cosign.pub", "evidence/oci/cosign.pub"):
            es = image_entries() + [entry(path)]
            rec = dict(EV_REC, drop_path=path)
            self.assertEqual(code_of(self, dp.check_coverage, es, [IMG_REC, rec]), "EVIDENCE_MISMATCH", path)

    def test_coverage_evidence_folder_must_belong_to_the_product(self):
        es = image_entries() + [entry(EV_PATH)]
        # oci: the folder starts with the product id and two dashes
        for pid in ("q", "pp", "p-"):
            rec = dict(EV_REC, product_id=pid)
            self.assertEqual(code_of(self, dp.check_coverage, es, [IMG_REC, rec]), "EVIDENCE_MISMATCH", pid)
        # rpm: the folder is the product id
        path = "evidence/rpm/p/gpg-key.asc"
        e = entry(path)
        rec = {"ecosystem": "evidence", "evidence_for": "rpm", "evidence_role": "gpg-key", "product_id": "p",
               "drop_path": path, "digest": "sha256:" + e["sha256"], "size_bytes": e["size"]}
        dp.check_coverage([e], [rec])
        for pid in ("pp", "p--x"):
            self.assertEqual(code_of(self, dp.check_coverage, [e], [dict(rec, product_id=pid)]),
                             "EVIDENCE_MISMATCH", pid)

    def test_coverage_oci_folder_suffix_must_be_16_lowercase_hex(self):
        # Each image has its own record here, so only the folder name can fail
        for suffix in ("ab", "0123456789ABCDEF", "0123456789abcdef0", "0123456789abcdeg", ""):
            folder = "p--" + suffix
            img = "content/oci/" + folder
            path = "evidence/oci/%s/cosign.pub" % folder
            es = image_entries(img) + [entry(path)]
            rec = dict(EV_REC, drop_path=path)
            self.assertEqual(code_of(self, dp.check_coverage, es, [dict(IMG_REC, drop_path=img), rec]),
                             "EVIDENCE_MISMATCH", suffix)

    def test_coverage_oci_evidence_needs_its_image_record(self):
        # no image record at all, and an image record of another product at the same folder
        es = [entry(EV_PATH)]
        self.assertEqual(code_of(self, dp.check_coverage, es, [EV_REC]), "EVIDENCE_MISMATCH")
        es = image_entries() + [entry(EV_PATH)]
        other = dict(IMG_REC, product_id="q")
        self.assertEqual(code_of(self, dp.check_coverage, es, [other, EV_REC]), "EVIDENCE_MISMATCH")

    def test_coverage_only_evidence_records_may_point_into_evidence(self):
        es = [entry(EV_PATH)]
        for dpath in (EV_PATH, EV_DIR, "evidence"):
            self.assertEqual(code_of(self, dp.check_coverage, es, [dict(FILE_REC, drop_path=dpath)]),
                             "EVIDENCE_MISMATCH", dpath)

    def test_coverage_oci_record_with_unhashable_fields_gets_its_own_code(self):
        es = image_entries() + [entry(EV_PATH)]
        for change in ({"product_id": ["x"]}, {"product_id": {"x": 1}}):   # the evidence is orphaned: coded, no crash
            self.assertEqual(code_of(self, dp.check_coverage, es, [dict(IMG_REC, **change), EV_REC]),
                             "EVIDENCE_MISMATCH", change)
        for dpath in (["content"], {"a": 1}):
            self.assertEqual(code_of(self, dp.check_coverage, es, [dict(IMG_REC, drop_path=dpath), EV_REC]),
                             "NO_DROP_PATH", dpath)

    def test_coverage_evidence_for_must_be_oci_or_rpm(self):
        es = image_entries() + [entry(EV_PATH)]
        for eco in ("raw", "ocp", None):
            rec = dict(EV_REC, evidence_for=eco)
            self.assertEqual(code_of(self, dp.check_coverage, es, [IMG_REC, rec]), "EVIDENCE_MISMATCH", eco)

    def test_coverage_evidence_digest_and_size_must_match_the_file(self):
        es = image_entries() + [entry(EV_PATH)]
        for change in ({"digest": "sha256:" + HEX}, {"size_bytes": 99}, {"size_bytes": True}, {"digest": None}):
            rec = dict(EV_REC, **change)
            self.assertEqual(code_of(self, dp.check_coverage, es, [IMG_REC, rec]), "EVIDENCE_MISMATCH", change)

    def test_evidence_file_names_match_the_evidence_module(self):
        import evidence
        self.assertEqual(dp.EVIDENCE_FILES, evidence.FILES)

    def test_coverage_scales(self):
        es = [entry("content/rpm/p/packages/f%d.rpm" % i) for i in range(30000)]
        dp.check_coverage(es, [{"ecosystem": "rpm", "drop_path": "content/rpm/p"}])

    def test_coverage_image_incomplete(self):
        for missing in range(4):   # each of oci-layout, index.json and the two blobs
            es = image_entries()
            del es[missing]
            self.assertEqual(code_of(self, dp.check_coverage, es, [IMG_REC]), "IMAGE_INCOMPLETE", missing)


class BudgetTest(unittest.TestCase):
    def test_effective_budget(self):
        self.assertEqual(dp.effective_budget(25, None), 25)
        self.assertEqual(dp.effective_budget(25, "1"), 1)
        self.assertEqual(dp.effective_budget(25, "40"), 25)
        for bad in ("x", "0", "-1", "nan"):
            self.assertEqual(code_of(self, dp.effective_budget, 25, bad), "BAD_BUDGET", bad)

    def test_catalog_budget(self):
        self.assertEqual(dp.catalog_budget("budget_gib: 25   # a drop\nother: 1\n"), 25)
        self.assertEqual(dp.catalog_budget("budget_gib: 2.5\n"), 2.5)

    def test_catalog_budget_refuses_bad(self):
        for text in ("other: 1\n", "budget_gib: lots\n", "budget_gib: true\n", "budget_gib:\n",
                     "- 1\n", "", "budget_gib: [1\n"):
            self.assertEqual(code_of(self, dp.catalog_budget, text), "BAD_CATALOG", text)

    def test_check_budget(self):
        dp.check_budget([entry("a", 2 * GIB)], 2)
        with self.assertRaises(dp.DropError) as cm:
            dp.check_budget([entry("a", 2 * GIB), entry("b", 1)], 2)
        self.assertEqual(cm.exception.code, "OVER_BUDGET")
        msg = str(cm.exception)
        self.assertIn("2147483649 bytes", msg)    # the total
        self.assertIn("2147483648 bytes", msg)    # the budget
        self.assertIn("2.00 GiB", msg)


class SumsTest(unittest.TestCase):
    def test_sha256sums_format(self):
        es = [entry("b/2"), entry("SHA256SUMS"), entry("a/1")]
        out = dp.sha256sums(es)
        self.assertTrue(out.endswith("\n"))
        lines = out.splitlines()
        self.assertEqual([ln[66:] for ln in lines], ["a/1", "b/2"])
        self.assertEqual(lines[0][:64], es[2]["sha256"])
        self.assertEqual(lines[0][64:66], "  ")


class SchemaTest(unittest.TestCase):
    @unittest.skipUnless(jsonschema and os.path.exists(SCHEMA), "jsonschema or schema missing")
    def test_schema_drop_path(self):
        with open(SCHEMA) as f:
            schema = json.load(f)
        rec = {"schema_version": 1, "product_id": "some-product", "ecosystem": "raw",
               "source_url": "https://example.com/f", "acquired_at": "2026-11-23T21:04:05Z",
               "digest": "sha256:" + HEX, "size_bytes": 1,
               "verification": {"method": "https", "result": "https-only"},
               "tool": {"name": "acquire_raw.py", "version": "1"},
               "catalog_commit": "0123456789abcdef0123456789abcdef01234567"}
        jsonschema.validate(rec, schema)
        jsonschema.validate(dict(rec, drop_path="content/rpm/p/packages/a.rpm"), schema)
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate(dict(rec, drop_path="/etc/passwd"), schema)
        rpm = dict(rec, ecosystem="rpm", metadata_type="primary",
                   repo_metadata={"revision": "1", "repomd_sha256": "sha256:" + HEX, "signature": "pinned-key"})
        jsonschema.validate(rpm, schema)


class Intake:
    """A local stand-in for the intake. It answers from a script of statuses (201 once it runs out)."""

    def __init__(self, statuses=()):
        self.requests = []
        outer = self
        script = list(statuses)

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_PUT(self):
                n = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(n)
                outer.requests.append({"method": self.command, "path": self.path, "body": body,
                                       "auth": self.headers.get("Authorization")})
                status = script.pop(0) if script else 201
                self.send_response(status)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def connect(self, host, port):
        return http.client.HTTPConnection("127.0.0.1", self.port)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


URL = "https://10.77.0.131:8443/repository/intake-raw"
DROP = "drop-20261123-57"


class PushTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def entries(self, files):
        for rel, data in files:
            write_file(self.tmp, rel, data)
        return [{"path": rel, "sha256": hashlib.sha256(d).hexdigest(), "size": len(d)} for rel, d in files]

    def test_push_puts_in_order(self):
        files = [("content/raw/p/a", b"alpha"), ("content/raw/p/b", b"b" * 3000000), ("records/raw/r.json", b"{}")]
        with Intake() as srv:
            n = dp.push(self.tmp, self.entries(files), URL, "uploader", "s3cr3t-token", None, DROP,
                        connect=srv.connect)
        self.assertEqual(n, 3)
        self.assertEqual([r["method"] for r in srv.requests], ["PUT"] * 3)
        self.assertEqual([r["path"] for r in srv.requests],
                         ["/repository/intake-raw/%s/%s" % (DROP, rel) for rel, _ in files])
        self.assertEqual([r["body"] for r in srv.requests], [d for _, d in files])
        want = "Basic " + base64.b64encode(b"uploader:s3cr3t-token").decode()
        self.assertTrue(all(r["auth"] == want for r in srv.requests))

    def test_push_sends_names_unencoded(self):
        files = [("content/rpm/p/packages/libstdc++-14.rpm", b"1"), ("content/raw/p/a~b^c", b"2")]
        with Intake() as srv:
            dp.push(self.tmp, self.entries(files), URL, "u", "p", None, DROP, connect=srv.connect)
        self.assertEqual([r["path"] for r in srv.requests],
                         ["/repository/intake-raw/%s/content/rpm/p/packages/libstdc++-14.rpm" % DROP,
                          "/repository/intake-raw/%s/content/raw/p/a~b^c" % DROP])

    def test_push_stops_at_first_failure(self):
        files = [("content/raw/p/a", b"1"), ("content/raw/p/b", b"2"), ("content/raw/p/c", b"3")]
        with Intake([201, 409]) as srv:
            with self.assertRaises(dp.DropError) as cm:
                dp.push(self.tmp, self.entries(files), URL, "u", "p", None, DROP, connect=srv.connect)
        self.assertEqual(cm.exception.code, "PUSH_FAILED")
        self.assertIn("content/raw/p/b", str(cm.exception))
        self.assertIn("409", str(cm.exception))
        self.assertEqual(len(srv.requests), 2)

    def test_push_refuses_changed_file(self):
        es = self.entries([("content/raw/p/a", b"1"), ("content/raw/p/b", b"22")])
        write_file(self.tmp, "content/raw/p/b", b"222")   # grew after the part step
        with Intake() as srv:
            code = code_of(self, dp.push, self.tmp, es, URL, "u", "p", None, DROP, srv.connect)
        self.assertEqual(code, "LIST_MISMATCH")
        self.assertEqual(len(srv.requests), 1)   # only the first file went

    def test_push_connection_error_is_push_failed(self):
        def refuse(host, port):
            raise ConnectionRefusedError("no")
        es = self.entries([("content/raw/p/a", b"1")])
        self.assertEqual(code_of(self, dp.push, self.tmp, es, URL, "u", "p", None, DROP, refuse), "PUSH_FAILED")

    def test_default_connection_has_a_timeout(self):
        seen = {}

        class Stub:
            def __init__(self, host, port, **kw):
                seen.update(kw)
                raise ConnectionRefusedError("stop here")
        es = self.entries([("content/raw/p/a", b"1")])
        real = dp.http.client.HTTPSConnection
        dp.http.client.HTTPSConnection = Stub
        self.addCleanup(setattr, dp.http.client, "HTTPSConnection", real)
        self.assertEqual(code_of(self, dp.push, self.tmp, es, URL, "u", "p", None, DROP), "PUSH_FAILED")
        self.assertEqual(seen.get("timeout"), dp.PUSH_TIMEOUT)
        self.assertGreater(dp.PUSH_TIMEOUT, 0)

    def test_push_error_hides_token(self):
        es = self.entries([("content/raw/p/a", b"1")])
        out = io.StringIO()
        with contextlib.redirect_stdout(out), Intake([401]) as srv:
            with self.assertRaises(dp.DropError) as cm:
                dp.push(self.tmp, es, URL, "u", "s3cr3t-token", None, DROP, connect=srv.connect)
            self.assertNotIn("s3cr3t-token", str(cm.exception))
        self.assertNotIn("s3cr3t-token", out.getvalue())

    def test_main_push(self):
        es = self.entries([("content/raw/p/a", b"1")])
        lst = os.path.join(self.tmp, "part-raw.json")
        with open(lst, "w") as f:
            json.dump({"drop": DROP, "eco": "raw", "files": es}, f)
        env = {"INTAKE_URL": URL, "INTAKE_USER": "u", "INTAKE_TOKEN": "s3cr3t-token"}
        out = io.StringIO()
        with contextlib.redirect_stdout(out), Intake() as srv:
            rc = dp.main(["push", "--dir", self.tmp, "--list", lst], env=env, connect=srv.connect)
        self.assertEqual(rc, 0)
        self.assertIn("OK pushed 1 files to %s" % DROP, out.getvalue())
        self.assertNotIn("s3cr3t-token", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = dp.main(["push", "--dir", self.tmp, "--list", lst], env={})
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_INTAKE", out.getvalue())


def image_files():
    return [(IMG + "/oci-layout", b"{}"), (IMG + "/index.json", b"{}"),
            (IMG + "/blobs/sha256/" + "b" * 64, b"B"), (IMG + "/blobs/sha256/" + "c" * 64, b"C")]


class MainTest(unittest.TestCase):
    ENV = {"CI_PIPELINE_IID": "57", "CI_PIPELINE_CREATED_AT": "2026-11-23T21:04:05Z"}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.cand = os.path.join(self.tmp, "candidates.yaml")
        with open(self.cand, "w") as f:
            f.write("budget_gib: 25\n")
        self.art = os.path.join(self.tmp, "art")   # the seal job's working folder: records/ only
        self.parts = {}
        self.build_part("oci", image_files() + [("records/oci/p--0123456789abcdef.json",
                                                 json.dumps(IMG_REC).encode())])
        self.build_part("rpm", [("content/rpm/p/packages/a.rpm", b"rpm-bytes"),
                                ("records/rpm/p--a.rpm.json", json.dumps(FILE_REC).encode())])
        raw = {"ecosystem": "raw", "drop_path": "content/raw/q"}
        self.build_part("raw", [("content/raw/q/f.tgz", b"raw-bytes"),
                                ("records/raw/q.json", json.dumps(raw).encode())])
        feed = {"ecosystem": "feed", "drop_path": "content/feed/y"}
        self.build_part("feed", [("content/feed/y/cves.json", b"feed-bytes"),
                                 ("records/feed/y.json", json.dumps(feed).encode())])
        self.build_part("ocp", [("content/ocp/x/" + n, d) for n, d in sorted(OCP_TARS.items())]
                        + [("records/ocp/x.json", json.dumps(ocp_rec()).encode())])
        cat = {"ecosystem": "catalog", "drop_path": "content/catalog/dmz-catalog-0123456789ab.bundle"}
        self.build_part("catalog", [("content/catalog/dmz-catalog-0123456789ab.bundle", b"bundle-bytes"),
                                    ("records/catalog/dmz-catalog.json", json.dumps(cat).encode())])

    def build_part(self, eco, files):
        d = os.path.join(self.tmp, "part-" + eco)
        for rel, data in files:
            write_file(d, rel, data)
            if rel.startswith("records/"):
                write_file(self.art, rel, data)
        self.parts[eco] = d

    def run_main(self, argv, env=None, connect=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = dp.main(argv, env=dict(self.ENV, **(env or {})), connect=connect)
        return rc, out.getvalue()

    def part(self, eco, env=None):
        lst = os.path.join(self.tmp, "part-%s.json" % eco)
        rc, out = self.run_main(["part", "--dir", self.parts[eco], "--eco", eco, "--candidates", self.cand,
                                 "--out", lst], env)
        return rc, out, lst

    def seal_args(self, lst, *extra):
        return ["seal", "--list", lst, "--candidates", self.cand, "--out",
                os.path.join(self.tmp, "SHA256SUMS"), "--root", self.art] + list(extra)

    def made_part(self, eco, env=None):
        rc, out, lst = self.part(eco, env)
        self.assertEqual(rc, 0, out)
        return lst

    def sums(self):
        with open(os.path.join(self.tmp, "SHA256SUMS"), newline="") as f:
            return f.read().splitlines()

    def edit_list(self, lst, fn):
        with open(lst) as f:
            data = json.load(f)
        fn(data)
        with open(lst, "w") as f:
            json.dump(data, f)

    def test_main_part_and_seal(self):
        lst = self.made_part("rpm")
        with open(lst) as f:
            data = json.load(f)
        self.assertEqual((data["drop"], data["eco"]), ("drop-20261123-57-rpm", "rpm"))
        self.assertEqual([e["path"] for e in data["files"]],
                         ["content/rpm/p/packages/a.rpm", "records/rpm/p--a.rpm.json"])
        rc, out = self.run_main(self.seal_args(lst, "--no-push"))
        self.assertEqual(rc, 0, out)
        self.assertIn("OK sealed drop-20261123-57-rpm: 2 files", out)
        lines = self.sums()
        self.assertEqual(len(lines), 2)
        paths = [ln[66:] for ln in lines]
        self.assertEqual(paths, sorted(paths))
        for ln in lines:
            with open(os.path.join(self.parts["rpm"], *ln[66:].split("/")), "rb") as f:
                self.assertEqual(ln[:64], hashlib.sha256(f.read()).hexdigest())

    def test_every_kind_seals_its_own_drop(self):
        counts = {"oci": 5, "rpm": 2, "raw": 2, "feed": 2, "ocp": 3, "catalog": 2}
        for eco in dp.ECOS:
            lst = self.made_part(eco)
            rc, out = self.run_main(self.seal_args(lst, "--no-push"))
            self.assertEqual(rc, 0, out)
            self.assertIn("OK sealed drop-20261123-57-%s: %d files" % (eco, counts[eco]), out)
            self.assertEqual(len(self.sums()), counts[eco])
            self.assertTrue(all(ln[66:].split("/")[1] == eco for ln in self.sums()))

    def test_seal_one_part(self):
        lst = self.made_part("feed")
        rc, out = self.run_main(self.seal_args(lst, "--no-push"))
        self.assertEqual(rc, 0, out)
        self.assertIn("OK sealed drop-20261123-57-feed: 2 files", out)
        self.assertEqual([ln[66:] for ln in self.sums()], ["content/feed/y/cves.json", "records/feed/y.json"])

    def test_part_prints_summary_and_errors(self):
        rc, out, _ = self.part("rpm")
        self.assertEqual(rc, 0, out)
        self.assertTrue(out.startswith("OK part rpm: 2 files, 0.00 GiB"), out)
        write_file(self.parts["rpm"], "content/rpm/p/packages/stray.tmp", b"x")
        rc, out, _ = self.part("rpm")
        self.assertEqual(rc, 1)
        self.assertIn("ERROR UNCOVERED_FILE", out)
        rc, out, _ = self.part("rpm", {"CI_PIPELINE_IID": "x"})
        self.assertIn("ERROR NO_PIPELINE", out)

    def test_part_unwritable_out_is_io_error(self):
        rc, out = self.run_main(["part", "--dir", self.parts["rpm"], "--eco", "rpm", "--candidates", self.cand,
                                 "--out", os.path.join(self.tmp, "no-such-dir", "p.json")])
        self.assertEqual(rc, 1)
        self.assertIn("ERROR IO_ERROR", out)

    def test_part_accepts_every_kind(self):
        for eco in dp.ECOS:
            with open(self.made_part(eco)) as f:
                data = json.load(f)
            self.assertEqual((data["eco"], data["drop"]), (eco, "drop-20261123-57-" + eco))
            self.assertTrue(all(e["path"].split("/")[1] == eco for e in data["files"]))
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):   # argparse refuses an eco outside ECOS
                dp.main(["part", "--dir", self.parts["rpm"], "--eco", "npm", "--candidates", self.cand,
                         "--out", os.path.join(self.tmp, "x.json")], env=self.ENV)

    def test_part_catalog(self):
        lst = self.made_part("catalog")
        with open(lst) as f:
            data = json.load(f)
        self.assertEqual([e["path"] for e in data["files"]],
                         ["content/catalog/dmz-catalog-0123456789ab.bundle", "records/catalog/dmz-catalog.json"])
        entries = dp.scan_part(self.parts["catalog"], "catalog")
        self.assertEqual(len(entries), 2)
        # A raw file in a catalog part is outside it.
        write_file(self.parts["catalog"], "content/raw/x", b"x")
        self.assertEqual(code_of(self, dp.scan_part, self.parts["catalog"], "catalog"), "OUTSIDE_PART")
        os.remove(os.path.join(self.parts["catalog"], "content", "raw", "x"))
        # The budget check stays on for a catalog part.
        rc, out, _ = self.part("catalog", {"DROP_BUDGET_GIB": "0.000000001"})
        self.assertEqual(rc, 1)
        self.assertIn("ERROR OVER_BUDGET", out)

    def test_part_empty(self):
        # Nothing new for the kind: no content/feed/ and no records/feed/ at all.
        lst = os.path.join(self.tmp, "part-feed-empty.json")
        for folder in (os.path.join(self.tmp, "no-such-folder"), os.path.join(self.tmp, "empty")):
            if folder.endswith("empty"):
                os.makedirs(folder)
            rc, out = self.run_main(["part", "--dir", folder, "--eco", "feed", "--candidates", self.cand,
                                     "--out", lst])
            self.assertEqual(rc, 0, out)
            self.assertNotIn("ERROR", out)
            with open(lst) as f:
                data = json.load(f)
            self.assertEqual((data["drop"], data["eco"], data["files"]),
                             ("drop-20261123-57-feed", "feed", []))

    def test_ocp_part_refuses_a_changed_or_extra_tar(self):
        write_file(self.parts["ocp"], "content/ocp/x/mirror_000001.tar", b"changed")
        rc, out, _ = self.part("ocp")
        self.assertEqual(rc, 1)
        self.assertIn("ERROR ARCHIVE_MISMATCH", out)
        self.assertNotIn("Traceback", out)
        write_file(self.parts["ocp"], "content/ocp/x/mirror_000001.tar", OCP_TARS["mirror_000001.tar"])
        write_file(self.parts["ocp"], "content/ocp/x/mirror_000009.tar", b"x")
        rc, out, _ = self.part("ocp")
        self.assertIn("ERROR ARCHIVE_UNLISTED", out)
        os.remove(os.path.join(self.parts["ocp"], "content", "ocp", "x", "mirror_000009.tar"))
        os.remove(os.path.join(self.parts["ocp"], "content", "ocp", "x", "mirror_000002.tar"))
        rc, out, _ = self.part("ocp")
        self.assertIn("ERROR ARCHIVE_MISSING", out)

    def test_ocp_seal_refuses_a_list_that_no_longer_matches_the_record(self):
        lst = self.made_part("ocp")
        self.edit_list(lst, lambda d: d["files"][0].update(sha256=HEX))
        rc, out = self.run_main(self.seal_args(lst, "--no-push"))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR ARCHIVE_MISMATCH", out)

    def test_ocp_record_without_archives_fails_part(self):
        write_file(self.parts["ocp"], "records/ocp/x.json",
                   json.dumps({"ecosystem": "ocp", "drop_path": "content/ocp/x"}).encode())
        rc, out, _ = self.part("ocp")
        self.assertEqual(rc, 1)
        self.assertIn("ERROR ARCHIVES_MISSING", out)

    def test_empty_command(self):
        lst = self.made_part("feed")
        rc, out = self.run_main(["empty", "--list", lst])
        self.assertEqual((rc, out), (1, ""))
        self.edit_list(lst, lambda d: d.update(files=[]))
        rc, out = self.run_main(["empty", "--list", lst])
        self.assertEqual((rc, out), (0, "NOTHING NEW feed\n"))

    def test_empty_command_bad_list_is_an_error_not_has_files(self):
        # The CI runs `if drop.py empty ...; then exit 0; fi`: only 0 may mean "nothing new".
        rc, out = self.run_main(["empty", "--list", os.path.join(self.tmp, "no-such.json")])
        self.assertEqual(rc, 2)
        self.assertIn("ERROR BAD_LIST", out)
        bad = os.path.join(self.tmp, "bad.json")
        with open(bad, "w") as f:
            f.write("{nope")
        rc, out = self.run_main(["empty", "--list", bad])
        self.assertEqual(rc, 2)
        self.assertIn("ERROR BAD_LIST", out)
        self.assertNotIn("NOTHING NEW", out)

    def test_seal_refuses_uncovered_content(self):
        lst = self.made_part("rpm")
        self.edit_list(lst, lambda d: d["files"].append(entry("content/rpm/p/packages/stray.tmp")))
        rc, out = self.run_main(self.seal_args(lst, "--no-push"))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR UNCOVERED_FILE", out)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "SHA256SUMS")))

    def test_seal_bad_out_bad_list(self):
        lst = self.made_part("rpm")
        args = self.seal_args(lst, "--no-push")
        args[args.index("--out") + 1] = os.path.join(self.tmp, "sums.txt")
        rc, out = self.run_main(args)
        self.assertEqual((rc, "ERROR BAD_OUT" in out), (1, True), out)
        with open(lst, "w") as f:
            f.write("{nope")
        rc, out = self.run_main(self.seal_args(lst, "--no-push"))
        self.assertEqual((rc, "ERROR BAD_LIST" in out), (1, True), out)

    def test_seal_allows_evidence_paths(self):
        write_file(self.parts["oci"], EV_PATH, b"key-bytes")
        good = dict(EV_REC, digest="sha256:" + hashlib.sha256(b"key-bytes").hexdigest(), size_bytes=9)
        rec = json.dumps(good).encode()
        write_file(self.parts["oci"], "records/oci/p--0123456789abcdef--cosign-key.json", rec)
        write_file(self.art, "records/oci/p--0123456789abcdef--cosign-key.json", rec)
        lst = self.made_part("oci")
        rc, out = self.run_main(self.seal_args(lst, "--no-push"))
        self.assertEqual(rc, 0, out)
        self.assertIn(EV_PATH, [ln[66:] for ln in self.sums()])
        # Evidence of another kind is outside this part.
        self.edit_list(lst, lambda d: d["files"].append(entry("evidence/rpm/p/gpg-key.asc")))
        rc, out = self.run_main(self.seal_args(lst, "--no-push"))
        self.assertEqual((rc, "ERROR OUTSIDE_PART" in out), (1, True), out)

    def test_part_and_seal_refuse_evidence_for_kinds_without_it(self):
        for eco, rel in (("catalog", "evidence/catalog/dmz-catalog/cosign.pub"), ("raw", "evidence/raw/q/cosign.pub"),
                         ("feed", "evidence/feed/y/cosign.pub"), ("ocp", "evidence/ocp/x/cosign.pub")):
            write_file(self.parts[eco], rel, b"x")
            rc, out, lst = self.part(eco)
            self.assertEqual((rc, "ERROR OUTSIDE_PART" in out), (1, True), (eco, out))
            os.remove(os.path.join(self.parts[eco], *rel.split("/")))
            rc, out, lst = self.part(eco)
            self.assertEqual(rc, 0, out)
            self.edit_list(lst, lambda d, rel=rel: d["files"].append(entry(rel)))
            rc, out = self.run_main(self.seal_args(lst, "--no-push"))
            self.assertEqual((rc, "ERROR OUTSIDE_PART" in out), (1, True), (eco, out))

    def test_seal_refuses_outside_part(self):
        lst = self.made_part("feed")
        self.edit_list(lst, lambda d: d["files"].append(entry("content/raw/q/x")))
        rc, out = self.run_main(self.seal_args(lst, "--no-push"))
        self.assertEqual((rc, "ERROR OUTSIDE_PART" in out), (1, True), out)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "SHA256SUMS")))

    def test_seal_refuses_bad_eco_in_list(self):
        lst = self.made_part("feed")
        self.edit_list(lst, lambda d: d.update(eco="npm"))
        rc, out = self.run_main(self.seal_args(lst, "--no-push"))
        self.assertEqual((rc, "ERROR BAD_ECO" in out), (1, True), out)

    def test_empty_budget_override_is_unset(self):
        rc, out, _ = self.part("rpm", {"DROP_BUDGET_GIB": ""})
        self.assertEqual(rc, 0, out)

    def test_seal_refuses_other_drop(self):
        # A list made for the oci drop of pipeline 57 does not seal in pipeline 58.
        lst = self.made_part("oci")
        rc, out = self.run_main(self.seal_args(lst, "--no-push"), {"CI_PIPELINE_IID": "58"})
        self.assertEqual(rc, 1)
        self.assertIn("ERROR DROP_MISMATCH", out)
        self.assertIn("drop-20261123-57-oci", out)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "SHA256SUMS")))

    def test_seal_refuses_list_for_another_kind(self):
        lst = self.made_part("feed")
        self.edit_list(lst, lambda d: d.update(drop="drop-20261123-57-oci"))
        rc, out = self.run_main(self.seal_args(lst, "--no-push"))
        self.assertEqual((rc, "ERROR DROP_MISMATCH" in out), (1, True), out)

    def test_seal_takes_one_list_not_lists(self):
        lst = self.made_part("feed")
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                dp.main(["seal", "--lists", lst, "--candidates", self.cand, "--out", "SHA256SUMS"], env=self.ENV)

    def test_seal_record_mismatch(self):
        lst = self.made_part("rpm")
        write_file(self.art, "records/rpm/p--a.rpm.json", b'{"tampered": true}')
        rc, out = self.run_main(self.seal_args(lst, "--no-push"))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR RECORD_MISMATCH", out)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "SHA256SUMS")))
        os.remove(os.path.join(self.art, "records", "rpm", "p--a.rpm.json"))
        rc, out = self.run_main(self.seal_args(lst, "--no-push"))
        self.assertIn("ERROR RECORD_MISMATCH", out)

    def test_seal_over_budget(self):
        lst = self.made_part("rpm")
        env = {"DROP_BUDGET_GIB": "0.000000001", "INTAKE_URL": URL, "INTAKE_USER": "u", "INTAKE_TOKEN": "t"}
        with Intake() as srv:
            rc, out = self.run_main(self.seal_args(lst), env, srv.connect)
        self.assertEqual(rc, 1)
        self.assertIn("ERROR OVER_BUDGET", out)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "SHA256SUMS")))
        self.assertEqual(srv.requests, [])

    def test_seal_uploads_sums_into_its_own_drop(self):
        lst = self.made_part("feed")
        env = {"INTAKE_URL": URL, "INTAKE_USER": "u", "INTAKE_TOKEN": "t"}
        with Intake() as srv:
            rc, out = self.run_main(self.seal_args(lst), env, srv.connect)
        self.assertEqual(rc, 0, out)
        self.assertEqual([(r["method"], r["path"]) for r in srv.requests],
                         [("PUT", "/repository/intake-raw/drop-20261123-57-feed/SHA256SUMS")])
        with open(os.path.join(self.tmp, "SHA256SUMS"), "rb") as f:
            self.assertEqual(srv.requests[0]["body"], f.read())


if __name__ == "__main__":
    unittest.main()
