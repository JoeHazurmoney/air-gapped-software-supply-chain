"""Tests for bin/acquire_oci.py (story P1-F2-S2).

    python3 -m unittest discover -s tests -v       # in the acquire project (the pipeline's unit-tests job)

A fake registry stands in for skopeo and cosign and writes real OCI layouts,
so the verification code runs on real files, including tampered ones. Each
way a digest can be wrong has a test that must fail with its ERROR code.
The record is also checked against catalog/schema/acquisition-record.schema.json
when that file and jsonschema are present (this repo's GitHub CI; the
acquire project has no catalog).
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import acquire_oci as ao  # noqa: E402
import drop  # noqa: E402
import ledger  # noqa: E402

SCHEMA = os.environ.get("ACQUIRE_RECORD_SCHEMA") or os.path.join(
    HERE, "..", "..", "..", "..", "catalog", "schema", "acquisition-record.schema.json")
try:
    import jsonschema
except ImportError:   # pragma: no cover
    jsonschema = None

OCI_INDEX = "application/vnd.oci.image.index.v1+json"
OCI_MANIFEST = "application/vnd.oci.image.manifest.v1+json"
REPO = "quay.io/example/image"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
KEY = b"-----BEGIN PUBLIC KEY-----\nfake\n-----END PUBLIC KEY-----\n"
KEY_SHA = ao.hashlib.sha256(KEY).hexdigest()


class Registry:
    """Content-addressed objects, like a registry."""

    def __init__(self):
        self.objects = {}

    def put(self, data):
        d = ao.sha256_bytes(data)
        self.objects[d] = data
        return d, len(data)

    def image(self, arch, variant=None, layer=b"layer", shared_layer=None):
        p = {"os": "linux", "architecture": arch}
        if variant:
            p["variant"] = variant
        cd, cs = self.put(json.dumps(dict(p, rootfs={"type": "layers"})).encode())
        ld, ls = self.put(shared_layer or layer + b"-" + arch.encode() + (variant or "").encode())
        manifest = {"schemaVersion": 2, "mediaType": OCI_MANIFEST,
                    "config": {"mediaType": "application/vnd.oci.image.config.v1+json", "digest": cd, "size": cs},
                    "layers": [{"mediaType": "application/vnd.oci.image.layer.v1.tar+gzip", "digest": ld, "size": ls}]}
        md, ms = self.put(json.dumps(manifest).encode())
        return {"mediaType": OCI_MANIFEST, "digest": md, "size": ms, "platform": p}

    def index(self, descs):
        return self.put(json.dumps({"schemaVersion": 2, "mediaType": OCI_INDEX, "manifests": descs}).encode())[0]


class FakeTools:
    """skopeo and cosign against a Registry. The tamper_* fields break one thing."""

    def __init__(self, reg, claims=None):
        self.reg = reg
        self.claims = claims            # None: a good claim for whatever is verified
        self.cosign_error = None
        self.key = KEY
        self.raw_override = {}          # digest -> bytes the "registry" serves instead
        self.tamper_blob = {}           # digest -> bytes written instead
        self.drop_blob = set()          # digests not written
        self.store_instead = {}         # manifest digest -> another manifest digest stored under its name
        self.copies, self.verifies = [], []
        self.signature = b'{"Base64Signature":"c2ln","Payload":"cGF5"}\n'   # what download_signature gives
        self.signature_error = None

    def skopeo_version(self):
        return "1.24.1"

    def cosign_version(self):
        return "v3.1.4"

    def inspect_raw(self, src):
        digest = src.rsplit("@", 1)[1]
        if digest in self.raw_override:
            return self.raw_override[digest]
        if digest not in self.reg.objects:
            raise ao.AcquireError("FETCH_FAILED", f"manifest unknown: {src}")
        return self.reg.objects[digest]

    def _write(self, layout, digest):
        if digest in self.drop_blob:
            return
        path = os.path.join(layout, "blobs", "sha256", digest.split(":", 1)[1])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(self.tamper_blob.get(digest, self.reg.objects[digest]))

    def copy(self, src, layout, ref_name):
        self.copies.append(src)
        digest = src.rsplit("@", 1)[1]
        digest = self.store_instead.get(digest, digest)
        manifest = json.loads(self.reg.objects[digest])
        for d in [digest, manifest["config"]["digest"]] + [l["digest"] for l in manifest["layers"]]:
            self._write(layout, d)
        with open(os.path.join(layout, "oci-layout"), "w", encoding="utf-8") as f:   # skopeo writes it too
            f.write('{"imageLayoutVersion": "1.0.0"}')
        idx_path = os.path.join(layout, "index.json")
        idx = {"schemaVersion": 2, "manifests": []}
        if os.path.exists(idx_path):
            with open(idx_path, encoding="utf-8") as f:
                idx = json.load(f)
        idx["manifests"].append({"mediaType": OCI_MANIFEST, "digest": digest, "size": len(self.reg.objects[digest]),
                                 "annotations": {ao.REF_NAME: ref_name}})
        with open(idx_path, "w", encoding="utf-8") as f:
            json.dump(idx, f)

    def fetch(self, url):
        return self.key

    def download_signature(self, image):
        if self.signature_error:
            raise ao.AcquireError("EVIDENCE_FAILED", self.signature_error)
        return self.signature

    def cosign_verify(self, image, args):
        self.verifies.append((image, args))
        if self.cosign_error:
            raise ao.AcquireError("SIGNATURE_INVALID", self.cosign_error)
        if self.claims is not None:
            return self.claims
        repo, digest = image.rsplit("@", 1)
        return [claim(repo, digest)]


def claim(repo, digest):
    return {"critical": {"identity": {"docker-reference": repo}, "image": {"docker-manifest-digest": digest},
                         "type": "cosign container image signature"}, "optional": {}}


def entry(images, method="digest", platforms=None, id_="example-image"):
    e = {"id": id_, "ecosystem": "oci", "source": {"images": images}, "verification": {"method": method}}
    if platforms:
        e["source"]["platforms"] = platforms
    if method == "cosign-key":
        e["verification"].update(cosign_key_url="https://example.com/cosign.pub", cosign_key_sha256=KEY_SHA)
    if method == "cosign-keyless":
        e["verification"].update(identity="https://github.com/example/image/.github/workflows/release.yml@refs/tags/v1",
                                 issuer="https://token.actions.githubusercontent.com")
    return e


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.reg = Registry()
        self.amd64 = self.reg.image("amd64")
        self.amd64v2 = self.reg.image("amd64", "v2")
        self.arm64 = self.reg.image("arm64", "v8")
        self.pin = self.reg.index([self.amd64, self.amd64v2, self.arm64])
        self.ref = f"{REPO}:1.0@{self.pin}"
        self.tools = FakeTools(self.reg)
        self.layout = os.path.join(self.tmp.name, "layout")

    def acquire_ev(self, e=None, env=None):
        """(record, evidence), as acquire_image returns them."""
        return ao.acquire_image(self.tools, e or entry([self.ref]), self.ref if e is None else e["source"]["images"][0],
                                self.layout, COMMIT, env if env is not None else {})

    def acquire(self, e=None, env=None):
        return self.acquire_ev(e, env)[0]

    def assertValid(self, rec):
        if jsonschema is None or not os.path.exists(SCHEMA):
            return
        with open(SCHEMA, encoding="utf-8") as f:
            errors = list(jsonschema.Draft202012Validator(json.load(f)).iter_errors(rec))
        self.assertEqual([e.message for e in errors], [])

    def assertFails(self, code, fn, *args):
        with self.assertRaises(ao.AcquireError) as cm:
            fn(*args)
        self.assertEqual(cm.exception.code, code, str(cm.exception))
        return cm.exception


class ParseRef(Base):
    def test_tag_is_dropped_digest_kept(self):
        self.assertEqual(ao.parse_ref(self.ref), (REPO, "1.0", self.pin))
        self.assertEqual(ao.parse_ref(f"localhost:5000/a/b@{self.pin}"), ("localhost:5000/a/b", None, self.pin))

    def test_not_digest_pinned(self):
        for bad in (f"{REPO}:1.0", f"{REPO}@sha256:abc", "", f"{REPO}:1.0@md5:" + "a" * 64):
            self.assertFails("NOT_DIGEST_PINNED", ao.parse_ref, bad)


class Platforms(Base):
    def test_plain_build_only(self):
        idx = json.loads(self.reg.objects[self.pin])
        got = ao.select_platforms(idx, ["linux/amd64", "linux/arm64"])
        self.assertEqual([(p, d["digest"]) for p, d in got],
                         [("linux/amd64", self.amd64["digest"]), ("linux/arm64/v8", self.arm64["digest"])])

    def test_platform_not_in_index(self):
        idx = json.loads(self.reg.objects[self.reg.index([self.amd64v2])])
        self.assertFails("PLATFORM_NOT_IN_INDEX", ao.select_platforms, idx, ["linux/amd64"])

    def test_platform_ambiguous(self):
        other = self.reg.image("amd64", layer=b"other")
        idx = json.loads(self.reg.objects[self.reg.index([self.amd64, other])])
        self.assertFails("PLATFORM_AMBIGUOUS", ao.select_platforms, idx, ["linux/amd64"])


class Acquire(Base):
    def test_digest_method_record(self):
        rec = self.acquire(env={"CI_PIPELINE_ID": "7", "CI_JOB_ID": "42", "CI_JOB_URL": "https://g/j/42",
                                "CI_RUNNER_DESCRIPTION": "acquire01-acquire"})
        self.assertEqual(rec["digest"], self.pin)
        self.assertEqual(rec["source_url"], f"docker://{REPO}@{self.pin}")
        self.assertEqual(rec["catalog_ref"], self.ref)
        self.assertEqual(rec["media_type"], OCI_INDEX)
        self.assertEqual(rec["verification"], {"method": "digest", "result": "unsigned-digest-pinned"})
        self.assertEqual(rec["tool"], {"name": "skopeo", "version": "1.24.1"})
        self.assertEqual([(c["platform"], c["digest"]) for c in rec["content"]], [("linux/amd64", self.amd64["digest"])])
        self.assertEqual(rec["job"], {"pipeline_id": 7, "job_id": 42, "job_url": "https://g/j/42", "runner": "acquire01-acquire"})
        self.assertEqual(self.tools.copies, [f"docker://{REPO}@{self.amd64['digest']}"])
        self.assertEqual(self.tools.verifies, [])
        self.assertEqual(rec["size_bytes"], rec["content"][0]["size_bytes"])
        self.assertValid(rec)

    def test_two_platforms_shared_blobs_counted_once(self):
        shared = b"a layer both platforms use"
        a = self.reg.image("amd64", shared_layer=shared)
        b = self.reg.image("arm64", shared_layer=shared)
        pin = self.reg.index([a, b])
        rec = self.acquire(entry([f"{REPO}@{pin}"], platforms=["linux/amd64", "linux/arm64"]))
        self.assertEqual([c["platform"] for c in rec["content"]], ["linux/amd64", "linux/arm64"])
        self.assertEqual(rec["size_bytes"], sum(c["size_bytes"] for c in rec["content"]) - len(shared))
        self.assertNotIn("catalog_ref", rec)
        self.assertValid(rec)

    def test_single_manifest_pin(self):
        rec = self.acquire(entry([f"{REPO}@{self.amd64['digest']}"]))
        self.assertEqual(rec["media_type"], OCI_MANIFEST)
        self.assertEqual([(c["platform"], c["digest"]) for c in rec["content"]], [("linux/amd64", self.amd64["digest"])])
        self.assertValid(rec)

    def test_single_manifest_of_another_platform(self):
        self.assertFails("PLATFORM_NOT_IN_INDEX", self.acquire, entry([f"{REPO}@{self.amd64v2['digest']}"]))

    def test_cosign_key_verified(self):
        rec = self.acquire(entry([self.ref], method="cosign-key"))
        v = rec["verification"]
        self.assertEqual((v["method"], v["result"], v["signed_digest"], v["key_sha256"]),
                         ("cosign-key", "verified", self.pin, KEY_SHA))
        self.assertEqual(v["tool"], {"name": "cosign", "version": "v3.1.4"})
        image, args = self.tools.verifies[0]
        self.assertEqual(image, f"{REPO}@{self.pin}")
        self.assertEqual(args[0], "--key")
        self.assertValid(rec)


class AcquireEvidence(Base):
    def roles(self, found):
        return [r for r, _, _, _ in found]

    def test_digest_entry_carries_index_manifest_only(self):
        rec, found = self.acquire_ev()
        self.assertEqual(self.roles(found), ["index-manifest"])
        _, data, verification, tool = found[0]
        self.assertEqual(data, self.reg.objects[self.pin])
        self.assertEqual(ao.sha256_bytes(data), self.pin)
        self.assertEqual(verification, {"method": "digest", "result": "unsigned-digest-pinned"})
        self.assertEqual(tool, rec["tool"])

    def test_cosign_key_entry_carries_three(self):
        rec, found = self.acquire_ev(entry([self.ref], method="cosign-key"))
        self.assertEqual(self.roles(found), ["index-manifest", "cosign-key", "cosign-signature"])
        by = {r: (d, v, t) for r, d, v, t in found}
        self.assertEqual(by["index-manifest"][0], self.reg.objects[self.pin])
        self.assertEqual(ao.hashlib.sha256(by["cosign-key"][0]).hexdigest(), KEY_SHA)
        self.assertEqual(by["cosign-signature"][0], self.tools.signature)
        for role in ("cosign-key", "cosign-signature"):
            self.assertEqual(by[role][1], rec["verification"])
            self.assertEqual(by[role][2], {"name": "cosign", "version": "v3.1.4"})
        self.assertNotIn("_key_bytes", rec["verification"], "the key bytes never reach the record")
        self.assertValid(rec)

    def test_keyless_entry_carries_index_manifest_only(self):
        rec, found = self.acquire_ev(entry([self.ref], method="cosign-keyless"))
        self.assertEqual(self.roles(found), ["index-manifest"])
        self.assertEqual(rec["verification"]["method"], "cosign-keyless")

    def test_signature_download_failure_fails_image(self):
        self.tools.signature_error = "no signatures"
        self.assertFails("EVIDENCE_FAILED", self.acquire, entry([self.ref], method="cosign-key"))
        self.assertEqual(self.tools.copies, [], "nothing is downloaded after the failure")

    def test_real_tool_refuses_an_empty_signature(self):
        t = ao.Tools()
        t._run = lambda argv, code: type("R", (), {"stdout": b"\n"})()
        self.assertFails("EVIDENCE_FAILED", t.download_signature, f"{REPO}@{self.pin}")

    def test_real_tool_refuses_an_index_manifest_over_1_mib(self):
        t = ao.Tools()
        t._run = lambda argv, code: type("R", (), {"stdout": b"x" * ((1 << 20) + 1)})()
        self.assertFails("EVIDENCE_FAILED", t.inspect_raw, f"docker://{REPO}@{self.pin}")
        t._run = lambda argv, code: type("R", (), {"stdout": b"x" * (1 << 20)})()
        self.assertEqual(len(t.inspect_raw(f"docker://{REPO}@{self.pin}")), 1 << 20)   # exactly 1 MiB is fine

    def test_real_tool_refuses_signature_output_over_1_mib(self):
        t = ao.Tools()
        t._run = lambda argv, code: type("R", (), {"stdout": b"x" * (1 << 20) + b"y"})()
        self.assertFails("EVIDENCE_FAILED", t.download_signature, f"{REPO}@{self.pin}")
        t._run = lambda argv, code: type("R", (), {"stdout": b"x" * (1 << 20)})()
        self.assertEqual(len(t.download_signature(f"{REPO}@{self.pin}")), 1 << 20)   # exactly 1 MiB is fine


class DigestMismatch(Base):
    """AC3: whatever doesn't hash to its digest fails, and nothing is recorded."""

    def test_index_bytes_differ_from_pin(self):
        self.tools.raw_override[self.pin] = self.reg.objects[self.pin] + b" "
        self.assertFails("DIGEST_MISMATCH", self.acquire)
        self.assertEqual(self.tools.copies, [], "nothing is copied once the index fails")

    def test_index_served_for_pin_is_another_index(self):
        self.tools.raw_override[self.pin] = self.reg.objects[self.reg.index([self.arm64, self.amd64])]
        self.assertFails("DIGEST_MISMATCH", self.acquire)

    def test_stored_manifest_is_not_the_one_the_index_names(self):
        self.tools.store_instead[self.amd64["digest"]] = self.amd64v2["digest"]
        self.assertFails("DIGEST_MISMATCH", self.acquire)

    def test_stored_manifest_bytes_altered(self):
        self.tools.tamper_blob[self.amd64["digest"]] = self.reg.objects[self.amd64["digest"]] + b"\n"
        self.assertFails("DIGEST_MISMATCH", self.acquire)

    def test_stored_layer_altered(self):
        layer = json.loads(self.reg.objects[self.amd64["digest"]])["layers"][0]["digest"]
        self.tools.tamper_blob[layer] = b"evil"
        self.assertFails("DIGEST_MISMATCH", self.acquire)

    def test_stored_config_altered(self):
        cfg = json.loads(self.reg.objects[self.amd64["digest"]])["config"]["digest"]
        self.tools.tamper_blob[cfg] = b"{}"
        self.assertFails("DIGEST_MISMATCH", self.acquire)

    def test_layer_missing(self):
        layer = json.loads(self.reg.objects[self.amd64["digest"]])["layers"][0]["digest"]
        self.tools.drop_blob.add(layer)
        self.assertFails("BLOB_MISSING", self.acquire)


    def test_descriptor_size_differs_from_the_blob(self):
        m = json.loads(self.reg.objects[self.amd64["digest"]])
        m["layers"][0]["size"] += 1
        md, ms = self.reg.put(json.dumps(m).encode())
        pin = self.reg.index([dict(self.amd64, digest=md, size=ms)])
        self.assertFails("SIZE_MISMATCH", self.acquire, entry([f"{REPO}@{pin}"]))

    def test_index_stored_where_a_manifest_belongs(self):
        blobs = os.path.join(self.layout, "blobs", "sha256")
        os.makedirs(blobs)
        with open(os.path.join(blobs, self.pin.split(":")[1]), "wb") as f:
            f.write(self.reg.objects[self.pin])
        with open(os.path.join(self.layout, "index.json"), "w", encoding="utf-8") as f:
            json.dump({"schemaVersion": 2, "manifests": [{"mediaType": OCI_INDEX, "digest": self.pin,
                                                          "annotations": {ao.REF_NAME: "x"}}]}, f)
        self.assertFails("DIGEST_MISMATCH", ao.verify_layout, self.layout, {"x": self.pin})

    def test_single_manifest_pin_tampered_layer(self):
        layer = json.loads(self.reg.objects[self.amd64["digest"]])["layers"][0]["digest"]
        self.tools.tamper_blob[layer] = b"evil"
        self.assertFails("DIGEST_MISMATCH", self.acquire, entry([f"{REPO}@{self.amd64['digest']}"]))

    def test_pin_that_is_not_json(self):
        pin, _ = self.reg.put(b"not json at all")
        self.assertFails("MANIFEST_INVALID", self.acquire, entry([f"{REPO}@{pin}"]))


class Signature(Base):
    def test_key_does_not_match_its_pin(self):
        self.tools.key = KEY + b"x"
        self.assertFails("KEY_HASH_MISMATCH", self.acquire, entry([self.ref], method="cosign-key"))
        self.assertEqual((self.tools.verifies, self.tools.copies), ([], []))

    def test_cosign_refuses(self):
        self.tools.cosign_error = "no signatures found"
        self.assertFails("SIGNATURE_INVALID", self.acquire, entry([self.ref], method="cosign-key"))
        self.assertEqual(self.tools.copies, [], "nothing unsigned is downloaded")

    def test_signature_for_another_digest(self):
        self.tools.claims = [claim(REPO, self.amd64["digest"])]
        self.assertFails("SIGNATURE_INVALID", self.acquire, entry([self.ref], method="cosign-key"))

    def test_signature_from_another_repo(self):
        self.tools.claims = [claim("quay.io/someone/else", self.pin)]
        self.assertFails("SIGNATURE_INVALID", self.acquire, entry([self.ref], method="cosign-key"))

    def test_no_claims(self):
        self.tools.claims = []
        self.assertFails("SIGNATURE_INVALID", self.acquire, entry([self.ref], method="cosign-key"))

    def test_one_good_claim_and_one_for_another_digest(self):
        self.tools.claims = [claim(REPO, self.pin), claim(REPO, self.amd64["digest"])]
        self.assertFails("SIGNATURE_INVALID", self.acquire, entry([self.ref], method="cosign-key"))

    def test_keyless_verified(self):
        e = entry([self.ref], method="cosign-keyless")
        rec = self.acquire(e)
        self.assertEqual((rec["verification"]["result"], rec["verification"]["signed_digest"]), ("verified", self.pin))
        _, args = self.tools.verifies[0]
        self.assertEqual(args, ["--certificate-identity", e["verification"]["identity"],
                                "--certificate-oidc-issuer", e["verification"]["issuer"]])
        self.assertValid(rec)

    def test_cosign_key_without_its_pins(self):
        e = entry([self.ref], method="cosign-key")
        del e["verification"]["cosign_key_sha256"]
        self.assertFails("METHOD_NOT_SUPPORTED", self.acquire, e)

    def test_key_url_must_be_https(self):
        for url in ("http://example.com/cosign.pub", "file:///etc/passwd"):
            self.assertFails("FETCH_FAILED", ao.Tools().fetch, url)

    def test_method_not_for_images(self):
        self.assertFails("METHOD_NOT_SUPPORTED", self.acquire, entry([self.ref], method="gpg"))


class Main(Base):
    def write_catalog(self, entries, extra=None):
        d = os.path.join(self.tmp.name, "entries")
        os.makedirs(d)
        for e in entries:
            with open(os.path.join(d, e["id"] + ".yaml"), "w", encoding="utf-8") as f:
                f.write(ao.yaml.safe_dump(e))
        for name, text in (extra or {}).items():
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(text)
        return d

    def run_main(self, catalog, *more):
        records, work = os.path.join(self.tmp.name, "records"), os.path.join(self.tmp.name, "work")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ao.main(["--catalog", catalog, "--catalog-commit", COMMIT, "--records", records, "--work", work, *more],
                         tools=self.tools, env={})
        return rc, out.getvalue(), records, work

    def test_one_bad_image_fails_the_run_and_the_good_one_is_recorded(self):
        bad = self.reg.index([self.amd64v2])   # no plain amd64
        cat = self.write_catalog(
            [entry([self.ref], id_="good-image"), entry([f"{REPO}@{bad}"], id_="bad-image"),
             {"id": "some-rpms", "ecosystem": "rpm", "source": {"packages": []}, "verification": {"method": "gpg"}}],
            extra={"commented-out.yaml": "# id: nothing\n"})
        rc, out, records, work = self.run_main(cat)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR PLATFORM_NOT_IN_INDEX bad-image", out)
        self.assertIn("OK good-image", out)
        self.assertIn("1 of 2 images acquired and verified", out)
        self.assertEqual(os.listdir(records), [f"good-image--{self.pin.split(':')[1][:16]}.json"])
        self.assertEqual(os.listdir(work) if os.path.exists(work) else [], [], "content is discarded")

    def test_work_folder_exists_before_the_first_copy(self):
        # skopeo's oci: destination needs its parent folder; no cosign-key image creates it here
        work = os.path.join(self.tmp.name, "missing", "work")
        seen = []
        real_copy = self.tools.copy

        def copy(src, layout, name):
            seen.append(os.path.isdir(os.path.dirname(layout)))
            real_copy(src, layout, name)
        self.tools.copy = copy
        cat = self.write_catalog([entry([self.ref])])
        records = os.path.join(self.tmp.name, "records")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ao.main(["--catalog", cat, "--catalog-commit", COMMIT, "--records", records, "--work", work],
                         tools=self.tools, env={})
        self.assertEqual(rc, 0, out.getvalue())
        self.assertEqual(seen, [True], "the work folder must exist when skopeo copies")
        self.assertTrue(os.path.isdir(work))

    def test_duplicate_platforms_are_taken_once(self):
        rec = self.acquire(entry([self.ref], platforms=["linux/amd64", "linux/amd64"]))
        self.assertEqual([c["platform"] for c in rec["content"]], ["linux/amd64"])

    def test_bad_id_names_no_path(self):
        outside = os.path.join(self.tmp.name, "outside")
        os.makedirs(outside)
        cat = self.write_catalog([entry([self.ref], id_="good-image")])
        with open(os.path.join(cat, "evil.yaml"), "w", encoding="utf-8") as f:
            f.write(ao.yaml.safe_dump(entry([self.ref], id_="../outside")))
        rc, out, records, work = self.run_main(cat)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR BAD_ENTRY ../outside", out)
        self.assertTrue(os.path.isdir(outside), "nothing outside --work is touched")
        self.assertIn("OK good-image", out)

    def test_an_unexpected_crash_is_coded_and_the_run_goes_on(self):
        other = self.reg.index([self.reg.image("amd64", layer=b"second")])
        real_copy, calls = self.tools.copy, []

        def copy(src, layout, name):
            calls.append(src)
            if len(calls) == 1:
                raise RuntimeError("disk full")
            real_copy(src, layout, name)
        self.tools.copy = copy
        cat = self.write_catalog([entry([self.ref], id_="a-image"), entry([f"{REPO}@{other}"], id_="b-image")])
        rc, out, _, _ = self.run_main(cat)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR INTERNAL a-image", out)
        self.assertIn("RuntimeError: disk full", out)
        self.assertIn("OK b-image", out)

    def run_drop(self, catalog, d, *more):
        return self.run_main(catalog, "--drop", d, *more)

    def read_json(self, path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def test_drop_moves_verified_layout(self):
        d = os.path.join(self.tmp.name, "drop")
        rc, out, records, work = self.run_drop(self.write_catalog([entry([self.ref], method="cosign-key")]), d)
        self.assertEqual(rc, 0, out)
        name = f"example-image--{self.pin.split(':')[1][:16]}"
        folder = os.path.join(d, "content", "oci", name)
        self.assertEqual(sorted(os.listdir(folder)), ["blobs", "index.json", "oci-layout"])
        rec = self.read_json(os.path.join(records, name + ".json"))
        self.assertEqual(rec["drop_path"], f"content/oci/{name}")
        self.assertEqual(rec, self.read_json(os.path.join(d, "records", "oci", name + ".json")))
        self.assertEqual(os.listdir(os.path.join(d, "content", "oci")), [name], "no .key folder in the drop")
        entries = drop.scan_part(d, "oci")
        drop.check_coverage(entries, drop.load_records(entries, d))
        self.assertEqual(os.listdir(work), [], "the work folder is empty: layout moved, .key deleted")
        self.assertIn("images moved to the drop", out)

    def drop_check(self, d):
        """The drop's own checks: coverage, and every evidence record against its file."""
        entries = drop.scan_part(d, "oci")
        drop.check_coverage(entries, drop.load_records(entries, d))
        return entries

    def test_main_drop_writes_evidence_and_records(self):
        d = os.path.join(self.tmp.name, "drop")
        schema = ["--schema", SCHEMA] if jsonschema and os.path.exists(SCHEMA) else []
        rc, out, records, work = self.run_drop(self.write_catalog([entry([self.ref], method="cosign-key")]), d, *schema)
        self.assertEqual(rc, 0, out)
        name = f"example-image--{self.pin.split(':')[1][:16]}"
        folder = os.path.join(d, "evidence", "oci", name)
        files = {"index-manifest": "index-manifest.json", "cosign-key": "cosign.pub",
                 "cosign-signature": "cosign-signature.json"}
        self.assertEqual(sorted(os.listdir(folder)), sorted(files.values()))
        with open(os.path.join(folder, "cosign.pub"), "rb") as f:
            self.assertEqual(f.read(), KEY)
        with open(os.path.join(folder, "index-manifest.json"), "rb") as f:
            self.assertEqual(f.read(), self.reg.objects[self.pin])
        for role, fname in files.items():
            rn = f"{name}--{role}.json"
            rec = self.read_json(os.path.join(d, "records", "oci", rn))
            self.assertEqual((rec["ecosystem"], rec["evidence_role"]), ("evidence", role))
            self.assertEqual(rec["drop_path"], f"evidence/oci/{name}/{fname}")
            self.assertEqual(rec, self.read_json(os.path.join(records, rn)), "the job artifact has it too")
        key_rec = self.read_json(os.path.join(d, "records", "oci", f"{name}--cosign-key.json"))
        self.assertEqual(key_rec["source_url"], "https://example.com/cosign.pub")
        self.drop_check(d)   # runs drop.check_evidence on every evidence record

    def test_main_without_drop_writes_no_evidence(self):
        rc, out, records, work = self.run_main(self.write_catalog([entry([self.ref], method="cosign-key")]))
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(os.listdir(records)), 1)

    def test_two_images_one_product_do_not_collide(self):
        other = self.reg.index([self.reg.image("amd64", layer=b"second")])
        d = os.path.join(self.tmp.name, "drop")
        cat = self.write_catalog([entry([self.ref, f"{REPO}@{other}"], method="cosign-key")])
        rc, out, records, work = self.run_drop(cat, d)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(os.listdir(os.path.join(d, "evidence", "oci"))), 2)
        self.assertEqual(len(os.listdir(os.path.join(d, "records", "oci"))), 8)   # 2 images x (record + 3)
        self.drop_check(d)

    def test_failed_image_leaves_no_evidence(self):
        d = os.path.join(self.tmp.name, "drop")
        real_place, calls = ao.evidence.place, []

        def place(*a):   # the second file fails, after the first was written
            calls.append(a)
            if len(calls) == 2:
                raise OSError(28, "No space left on device")
            return real_place(*a)
        ao.evidence.place = place
        self.addCleanup(setattr, ao.evidence, "place", real_place)
        rc, out, records, work = self.run_drop(self.write_catalog([entry([self.ref], method="cosign-key")]), d)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR DROP_FAILED", out)
        self.assertFalse(os.path.exists(os.path.join(d, "evidence", "oci", f"example-image--{self.pin.split(':')[1][:16]}")))
        self.assertEqual(os.listdir(records), [])
        self.assertEqual(os.listdir(os.path.join(d, "records", "oci")), [])
        self.assertEqual(os.listdir(os.path.join(d, "content", "oci")), [], "the moved layout is removed too")

    def test_invalid_evidence_record_leaves_no_evidence(self):
        d = os.path.join(self.tmp.name, "drop")
        orig = ao.record_validator

        class OnlyEvidence:   # the image's own record passes; its evidence does not
            def iter_errors(self, rec):
                class E:
                    path, message = [], "no"
                return [E()] if rec["ecosystem"] == "evidence" else []
        ao.record_validator = lambda _p: OnlyEvidence()
        self.addCleanup(setattr, ao, "record_validator", orig)
        cat = self.write_catalog([entry([self.ref], method="cosign-key")])
        rc, out, records, work = self.run_drop(cat, d, "--schema", "x")
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR RECORD_INVALID", out)
        self.assertFalse(os.path.exists(d))
        self.assertEqual(os.listdir(records), [])

    def test_drop_skips_failed_image(self):
        digest = self.amd64["digest"]
        manifest = json.loads(self.reg.objects[digest])
        self.tools.tamper_blob[manifest["layers"][0]["digest"]] = b"tampered"
        d = os.path.join(self.tmp.name, "drop")
        rc, out, records, work = self.run_drop(self.write_catalog([entry([self.ref])]), d)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR DIGEST_MISMATCH", out)
        self.assertFalse(os.path.exists(d), "nothing reaches the drop")
        self.assertEqual(os.listdir(records), [])

    def test_drop_leaves_an_invalid_record_unmoved(self):
        d = os.path.join(self.tmp.name, "drop")
        orig = ao.record_validator

        class Never:
            def iter_errors(self, rec):
                class E:
                    path, message = [], "no"
                return [E()]
        ao.record_validator = lambda _p: Never()
        self.addCleanup(setattr, ao, "record_validator", orig)
        rc, out, records, work = self.run_drop(self.write_catalog([entry([self.ref])]), d, "--schema", "x")
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR RECORD_INVALID", out)
        self.assertFalse(os.path.exists(d))
        self.assertEqual(os.listdir(records), [])

    def test_drop_failure_is_coded_and_the_run_goes_on(self):
        other = self.reg.index([self.reg.image("amd64", layer=b"second")])
        d = os.path.join(self.tmp.name, "drop")
        real = os.replace

        def flaky(src, dst):
            if os.path.basename(src).startswith("a-image-"):
                raise OSError(18, "Invalid cross-device link")
            return real(src, dst)
        os.replace = flaky
        self.addCleanup(setattr, os, "replace", real)
        cat = self.write_catalog([entry([self.ref], id_="a-image"), entry([f"{REPO}@{other}"], id_="b-image")])
        rc, out, records, work = self.run_drop(cat, d)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR DROP_FAILED a-image", out)
        self.assertIn("OSError", out)
        self.assertEqual([n for n in os.listdir(records) if n.startswith("a-image")], [], "no record claims it")
        self.assertEqual(sorted(n.split("--")[0] for n in os.listdir(os.path.join(d, "records", "oci"))),
                         ["b-image"] * 2, "b-image's record and its index manifest's; nothing of a-image")
        self.assertIn("OK b-image", out)
        self.assertIn("1 of 2 images", out)
        self.assertEqual(os.listdir(work), [])

    def test_an_oserror_during_acquisition_is_internal_not_drop_failed(self):
        other = self.reg.index([self.reg.image("amd64", layer=b"second")])
        real_copy, calls = self.tools.copy, []

        def copy(src, layout, name):
            calls.append(src)
            if len(calls) == 1:
                raise ConnectionResetError("reset by peer")
            real_copy(src, layout, name)
        self.tools.copy = copy
        d = os.path.join(self.tmp.name, "drop")
        cat = self.write_catalog([entry([self.ref], id_="a-image"), entry([f"{REPO}@{other}"], id_="b-image")])
        rc, out, _, _ = self.run_drop(cat, d)
        self.assertEqual(rc, 1, out)
        self.assertIn("ERROR INTERNAL a-image", out)
        self.assertNotIn("DROP_FAILED", out)
        self.assertIn("OK b-image", out)

    def test_drop_and_keep_conflict(self):
        cat = self.write_catalog([entry([self.ref])])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            self.run_drop(cat, os.path.join(self.tmp.name, "drop"), "--keep")
        self.assertEqual(cm.exception.code, 2)

    def test_without_drop_unchanged(self):
        rc, out, records, work = self.run_main(self.write_catalog([entry([self.ref])]))
        self.assertEqual(rc, 0, out)
        for n in os.listdir(records):
            self.assertNotIn("drop_path", self.read_json(os.path.join(records, n)))
        self.assertIn("1 of 1 images acquired and verified; content discarded (records only)", out)

    def test_keep(self):
        cat = self.write_catalog([entry([self.ref])])
        rc, out, records, work = self.run_main(cat, "--keep")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(os.listdir(work)), 1)

    def test_no_images_is_an_error(self):
        cat = self.write_catalog([entry([self.ref])])
        rc, out, _, _ = self.run_main(cat, "--only", "nothing-here")
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_IMAGES", out)

    # ---- S8: skip what the ledger says was sent ----

    def sent_file(self, keys):
        path = os.path.join(self.tmp.name, "sent.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"sent": {k: "drop-20261101-5-oci" for k in keys}}, f)
        return path

    def run_s8(self, catalog, sent_keys, *more):
        d = os.path.join(self.tmp.name, "drop")
        pins_out = os.path.join(self.tmp.name, "pins-out.json")
        rc, out, records, work = self.run_main(catalog, "--drop", d, "--sent", self.sent_file(sent_keys),
                                               "--pins-out", pins_out, *more)
        with open(pins_out, encoding="utf-8") as f:
            return rc, out, d, json.load(f)

    def key_of(self, e):
        return ledger.pin_keys(e)[0]["key"]

    def test_sent_skips_and_prints(self):
        e1 = entry([self.ref], id_="one-image")
        other = self.reg.index([self.amd64])
        e2 = entry([f"{REPO}2@{other}"], id_="two-image")
        cat = self.write_catalog([e1, e2])
        rc, out, d, pins = self.run_s8(cat, [self.key_of(e1)])
        self.assertEqual(rc, 0, out)
        self.assertIn(f"SKIP one-image {self.key_of(e1)} sent in drop-20261101-5-oci", out)
        self.assertNotIn("OK one-image", out)
        self.assertIn("OK two-image", out)
        self.assertEqual(os.listdir(os.path.join(d, "content", "oci")), [f"two-image--{other.split(':')[1][:16]}"])
        self.assertEqual(pins, {"eco": "oci", "pins": [{"id": "two-image", "key": self.key_of(e2)}], "feeds": []})

    def test_all_skipped_exits_zero(self):
        e1 = entry([self.ref])
        rc, out, d, pins = self.run_s8(self.write_catalog([e1]), [self.key_of(e1)])
        self.assertEqual(rc, 0, out)
        self.assertNotIn("NO_IMAGES", out)
        self.assertFalse(os.path.exists(os.path.join(d, "content")), "nothing in the drop")
        self.assertEqual(pins, {"eco": "oci", "pins": [], "feeds": []})

    def test_pins_out_lists_moved_only(self):
        bad = self.reg.index([self.amd64v2])   # no plain amd64: fails its check
        good, badent = entry([self.ref], id_="good-image"), entry([f"{REPO}@{bad}"], id_="bad-image")
        rc, out, d, pins = self.run_s8(self.write_catalog([good, badent]), [])
        self.assertEqual(rc, 1, out)
        self.assertEqual(pins["pins"], [{"id": "good-image", "key": self.key_of(good)}])

    def test_platform_change_not_skipped(self):
        old = entry([self.ref], id_="example-image")
        new = entry([self.ref], id_="example-image", platforms=["linux/amd64", "linux/arm64/v8"])
        self.assertNotEqual(self.key_of(old), self.key_of(new))
        rc, out, d, pins = self.run_s8(self.write_catalog([new]), [self.key_of(old)])
        self.assertEqual(rc, 0, out)
        self.assertNotIn("SKIP", out)
        self.assertEqual(pins["pins"], [{"id": "example-image", "key": self.key_of(new)}])

    def test_no_images_still_an_error_with_sent(self):
        e1 = entry([self.ref])
        rc, out, d, pins = self.run_s8(self.write_catalog([e1]), [], "--only", "nothing-here")
        self.assertEqual(rc, 1)
        self.assertIn("ERROR NO_IMAGES", out)

    def test_bad_sent_file_stops_before_any_fetch(self):
        cat = self.write_catalog([entry([self.ref])])
        bad = os.path.join(self.tmp.name, "bad.json")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("not json")
        rc, out, _, work = self.run_main(cat, "--drop", os.path.join(self.tmp.name, "drop"), "--sent", bad)
        self.assertEqual(rc, 1)
        self.assertIn("ERROR BAD_SENT", out)
        self.assertNotIn("OK ", out)
        self.assertEqual(os.listdir(work) if os.path.exists(work) else [], [])

    @unittest.skipIf(jsonschema is None or not os.path.exists(SCHEMA), "no jsonschema or no catalog schema here")
    def test_schema_option_validates(self):
        cat = self.write_catalog([entry([self.ref])])
        rc, out, _, _ = self.run_main(cat, "--schema", SCHEMA)
        self.assertEqual(rc, 0, out)
        bad_commit = os.path.join(self.tmp.name, "x")
        os.makedirs(bad_commit)
        records, work = os.path.join(bad_commit, "r"), os.path.join(bad_commit, "w")
        out2 = io.StringIO()
        with contextlib.redirect_stdout(out2):
            rc2 = ao.main(["--catalog", cat, "--catalog-commit", "not-a-sha", "--records", records, "--work", work,
                           "--schema", SCHEMA], tools=self.tools, env={})
        self.assertEqual(rc2, 1)
        self.assertIn("ERROR RECORD_INVALID", out2.getvalue())


if __name__ == "__main__":
    unittest.main()
