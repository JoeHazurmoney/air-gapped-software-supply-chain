"""Tests for bin/check_oci.py (story P1-F4-S1).

    python -m unittest discover -s tests -v       # in lab/seed/vetting

The index, key and signature are the Task 2 bootc fixtures (real vendor files). The fake registry
and fake tools stand in for skopeo and cosign. The real cosign runs in test_cosign_real.py.
"""
import base64
import hashlib
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
sys.path.insert(0, HERE)
import checks  # noqa: E402
import check_oci  # noqa: E402
import drop_map as dmap  # noqa: E402
import evidence as ev  # noqa: E402
import tools as tl  # noqa: E402
from test_drop_map import FakeNexus as MapNexus, build_drop  # noqa: E402
from verdict import combine  # noqa: E402

FIX = os.path.join(HERE, "fixtures", "bootc")
DROP = "drop-20261125-92-oci"
PID = "almalinux-bootc-10.3"
NAME = PID + "--c9cf2e865a24db32"
FOLDER = "content/oci/" + NAME
PIN = "sha256:c9cf2e865a24db3294e4983d4041af7436a55a2561a3bafa5b54c8bd01443cb8"
AMD64 = "sha256:32d6ada827761b63a578291da6f2cf75e995701a445e7f064a3a4ee7441bfea7"
AMD64_V2 = "sha256:464d418bb6d2fefdb2c5a1a61e842ab7b048b461fb58e3f6309104d9f6547430"
ARM64 = "sha256:42f350ecd435b0c318174e092263a060199af57c326d531d522163b0666e510e"
KEY_SHA = "e9a7a126b7e8b37037ce81ea9125a7c00fe5435721b3b8f20eecde8dac2efaeb"
VERIFIED = (0, b"", b"Verified OK\n")
BAD_SIG = (1, b"", b"Error: invalid signature when validating ASN.1 encoded signature\n")


def fixture(name):
    with open(os.path.join(FIX, name), "rb") as f:
        return f.read()


def entry(method="cosign-key", platforms=None, pins=(PIN,), key_sha=KEY_SHA):
    ver = {"method": method}
    if method == "cosign-key":
        ver["cosign_key_sha256"] = key_sha
    src = {"images": ["quay.io/almalinuxorg/almalinux-bootc@" + p for p in pins]}
    if platforms:
        src["platforms"] = platforms
    return {"id": PID, "ecosystem": "oci", "source": src, "verification": ver}


BOOTC = entry(platforms=["linux/amd64", "linux/arm64"])


class Nexus(MapNexus):
    def download(self, repo, path, dest):
        with open(dest, "wb") as f:
            f.write(self.get(repo, path))


class FakeRegistry:
    """Serves manifests by digest. Anything not listed hashes wrong on purpose unless `honest`."""

    def __init__(self, manifests=None):
        self.manifests = manifests or {}
        self.calls = []

    def inspect_raw(self, repo, digest):
        self.calls.append((repo, digest))
        return self.manifests.get(digest, b"not the manifest")


class FakeTools:
    def __init__(self, result=VERIFIED):
        self.result = result
        self.calls = []

    def run(self, argv, stdin=None, timeout=None):
        self.calls.append(argv)
        return self.result


def make(index=None, key=None, sig=None, digests=(AMD64, ARM64), registry=None, tools=None, roles=None):
    """-> (item, ctx). Defaults to the real bootc evidence. `None` for a file leaves it out."""
    files = {"index-manifest": index if index is not None else fixture("index-manifest.json"),
             "cosign-key": key if key is not None else fixture("cosign.pub"),
             "cosign-signature": sig if sig is not None else fixture("cosign-signature.json")}
    roles = roles if roles is not None else tuple(files)
    records = {"oci/" + NAME: {"ecosystem": "oci", "product_id": PID, "drop_path": FOLDER}}
    evidence = {}
    for role in roles:
        dp = "evidence/oci/%s/%s" % (NAME, ev.FILES[role])
        records["oci/%s--%s" % (NAME, role)] = {"ecosystem": "evidence", "evidence_for": "oci",
                                                "evidence_role": role, "product_id": PID, "drop_path": dp}
        evidence[dp] = files[role]
    images = {FOLDER: [{"platform": "linux/amd64" if d != ARM64 else "linux/arm64", "digest": d, "tag": d[7:23]}
                       for d in digests]}
    # The map check needs one image per entry. With no digests, read a placeholder, then empty it: check_oci
    # still has to cope with an item that lists none.
    placeholder = {FOLDER: [{"platform": "linux/amd64", "digest": "sha256:" + "f" * 64}]}
    nexus, sums = build_drop(DROP, {}, records, images=images if digests else placeholder, evidence=evidence)
    nexus.__class__ = Nexus
    dm = dmap.read_drop(nexus, DROP, sums)
    if not digests:
        dm.items[0].images = []
    work = tempfile.mkdtemp()
    ctx = checks.Ctx(nexus, tools or FakeTools(), registry or FakeRegistry(), work, dm)
    return dm.items[0], ctx


def by_name(result):
    return {c.name: c for c in result}


class Base(unittest.TestCase):
    def tearDown(self):
        pass

    def run_check(self, ent=BOOTC, **kw):
        self.item, self.ctx = make(**kw)
        self.addCleanup(lambda: __import__("shutil").rmtree(self.ctx.workdir, ignore_errors=True))
        self.result = check_oci.check_image(self.item, ent, self.ctx)
        return by_name(self.result)


class NoEvidenceTests(Base):
    def test_no_evidence_is_not_checkable_but_stored_still_checked(self):
        # Tonight's state: drops from before #57 carry no evidence. Build one with real hashes.
        m1, m2 = b"manifest one", b"manifest two"
        d1, d2 = ("sha256:" + hashlib.sha256(m).hexdigest() for m in (m1, m2))
        reg = FakeRegistry({d1: m1, d2: m2})
        c = self.run_check(roles=(), digests=(d1, d2), registry=reg)
        self.assertEqual([x.name for x in self.result], ["stored", "index", "signature", "catalog-match"])
        self.assertEqual((c["stored"].result, c["index"].code, c["signature"].code),
                         ("passed", "NO_EVIDENCE", "NO_EVIDENCE"))
        self.assertEqual(combine(self.result), ("not-checkable", "NO_EVIDENCE"))
        self.assertEqual(reg.calls, [(PID, d1), (PID, d2)])


class StoredTests(Base):
    def test_stored_digest_mismatch_rejected(self):
        m1 = b"manifest one"
        d1 = "sha256:" + hashlib.sha256(m1).hexdigest()
        c = self.run_check(roles=(), digests=(d1, AMD64), registry=FakeRegistry({d1: m1}))
        self.assertEqual((c["stored"].result, c["stored"].code), ("failed", "STORED_DIGEST_MISMATCH"))
        self.assertEqual(combine(self.result), ("rejected", "STORED_DIGEST_MISMATCH"))

    def test_a_digest_that_is_not_text_is_rejected_not_a_crash(self):
        # index.json is DMZ-written: a list as a digest must not reach set() or the registry.
        idx, pin, dig, reg = synthetic()
        ent = entry(platforms=["linux/amd64", "linux/arm64"], pins=(pin,))
        item, ctx = make(roles=("index-manifest",), index=idx, registry=reg, digests=(dig["amd64"], dig["arm64"]))
        item.images = item.images + [{"platform": "linux/amd64", "digest": ["sha256:x"], "tag": "t"}]
        result = check_oci.check_image(item, ent, ctx)
        c = by_name(result)
        self.assertEqual((c["stored"].result, c["stored"].code), ("failed", "STORED_DIGEST_MISMATCH"))
        self.assertEqual(c["index"].code, "PLATFORM_MISMATCH")
        self.assertEqual(combine(result)[0], "rejected")
        self.assertNotIn(["sha256:x"], [call[1] for call in reg.calls])

    def test_no_registry_reader_is_not_checkable(self):
        item, ctx = make(roles=())
        ctx.registry = None
        c = by_name(check_oci.check_image(item, BOOTC, ctx))
        self.assertEqual(c["stored"].code, "NO_REGISTRY")


def synthetic(entry_method="cosign-key"):
    """A hash-correct image: two manifests, an index listing them, an entry that pins it."""
    m = {"amd64": b"manifest amd64", "arm64": b"manifest arm64"}
    dig = {a: "sha256:" + hashlib.sha256(b).hexdigest() for a, b in m.items()}
    idx = json.dumps({"schemaVersion": 2, "manifests": [
        {"digest": dig[a], "platform": {"os": "linux", "architecture": a}} for a in m]}).encode()
    pin = "sha256:" + hashlib.sha256(idx).hexdigest()
    reg = FakeRegistry({dig[a]: m[a] for a in m})
    return idx, pin, dig, reg


class FullPassTests(Base):
    def synth_line(self, pin):
        import base64
        payload = json.dumps({"critical": {"image": {"docker-manifest-digest": pin}}}).encode()
        return json.dumps({"Base64Signature": base64.b64encode(b"sig").decode(),
                           "Payload": base64.b64encode(payload).decode()}).encode()

    def test_everything_good_is_passed_overall(self):
        idx, pin, dig, reg = synthetic()
        key = fixture("cosign.pub")
        ent = entry(platforms=["linux/amd64", "linux/arm64"], pins=(pin,))
        c = self.run_check(ent=ent, index=idx, sig=self.synth_line(pin), digests=tuple(dig.values()),
                           registry=reg, tools=FakeTools(VERIFIED))
        self.assertEqual([x.name for x in self.result], ["stored", "index", "signature", "catalog-match"])
        self.assertEqual([x.result for x in self.result], ["passed"] * 4)
        self.assertEqual(combine(self.result), ("passed", None))
        self.assertEqual({r for r, _ in reg.calls}, {PID})  # the repo is the product id

    def test_extra_stored_manifest_rejected(self):
        idx, pin, dig, reg = synthetic()
        extra = b"an unrelated manifest"
        d3 = "sha256:" + hashlib.sha256(extra).hexdigest()
        reg.manifests[d3] = extra
        ent = entry(platforms=["linux/amd64", "linux/arm64"], pins=(pin,))
        c = self.run_check(ent=ent, index=idx, sig=self.synth_line(pin), digests=(*dig.values(), d3),
                           registry=reg)
        self.assertEqual(c["stored"].result, "passed")
        self.assertEqual((c["index"].result, c["index"].code), ("failed", "PLATFORM_MISMATCH"))

    def test_empty_images_is_stored_mismatch(self):
        c = self.run_check(roles=(), digests=())
        self.assertEqual((c["stored"].result, c["stored"].code), ("failed", "STORED_DIGEST_MISMATCH"))


class CatalogMatchTests(Base):
    def synth_run(self, extra=None, pins=None, **kw):
        idx, pin, dig, reg = synthetic()
        ent = entry("digest", platforms=["linux/amd64", "linux/arm64"], pins=pins or (pin,))
        digests = tuple(dig.values())
        if extra:
            reg.manifests[extra[0]] = extra[1]
            digests += (extra[0],)
        kw.setdefault("index", idx)
        kw.setdefault("roles", ("index-manifest",))
        return self.run_check(ent=ent, digests=digests, registry=reg, **kw), pin

    def test_pinned_image_matches_by_digest(self):
        c, pin = self.synth_run()
        self.assertEqual([x.name for x in self.result], ["stored", "index", "catalog-match"])
        self.assertEqual(c["catalog-match"].result, "passed")
        self.assertEqual(c["catalog-match"].match, {"entry": PID, "by": "digest", "value": pin})
        self.assertEqual(combine(self.result), ("passed", None))

    def test_unpinned_index_is_not_in_catalog(self):
        c, _ = self.synth_run(pins=("sha256:" + "0" * 64,))
        self.assertEqual((c["index"].result, c["index"].code), ("failed", "NOT_PINNED"))
        self.assertEqual(self.result[-1].name, "catalog-match")
        self.assertEqual((self.result[-1].result, self.result[-1].code), ("failed", "NOT_IN_CATALOG"))
        self.assertIsNone(self.result[-1].match)
        self.assertEqual(combine(self.result), ("rejected", "NOT_PINNED"))

    def test_extra_stored_manifest_is_not_in_catalog(self):
        extra = b"an unrelated manifest"
        c, _ = self.synth_run(extra=("sha256:" + hashlib.sha256(extra).hexdigest(), extra))
        self.assertEqual((c["index"].result, c["index"].code), ("failed", "PLATFORM_MISMATCH"))
        self.assertEqual((c["catalog-match"].result, c["catalog-match"].code), ("failed", "NOT_IN_CATALOG"))
        self.assertEqual(combine(self.result), ("rejected", "PLATFORM_MISMATCH"))

    def test_no_index_evidence_match_is_no_evidence(self):
        c = self.run_check(roles=())
        self.assertEqual(c["index"].code, "NO_EVIDENCE")
        self.assertEqual((c["catalog-match"].result, c["catalog-match"].code), ("not-checkable", "NO_EVIDENCE"))
        self.assertEqual(self.result[-1].name, "catalog-match")


class KeylessTests(Base):
    def keyless(self, pinned=True, **kw):
        idx, pin, dig, reg = synthetic()
        pins = (pin,) if pinned else ("sha256:" + "0" * 64,)
        ent = entry("cosign-keyless", platforms=["linux/amd64", "linux/arm64"], pins=pins)
        self.run_check(ent=ent, index=idx, digests=tuple(dig.values()), registry=reg, roles=("index-manifest",))
        return pin

    def test_keyless_entry_unpinned_image_is_rejected(self):
        self.keyless(pinned=False)
        self.assertEqual(combine(self.result), ("rejected", "NOT_PINNED"))

    def test_keyless_entry_pinned_image_is_not_checkable(self):
        pin = self.keyless()
        self.assertEqual([x.name for x in self.result], ["stored", "index", "signature", "catalog-match"])
        sig = self.result[2]
        self.assertEqual((sig.result, sig.code), ("not-checkable", "NO_OFFLINE_CHECK"))
        self.assertEqual(sig.detail, "a keyless signature needs the vendor's transparency log")
        self.assertEqual(combine(self.result), ("not-checkable", "NO_OFFLINE_CHECK"))
        self.assertEqual(self.result[-1].match, {"entry": PID, "by": "digest", "value": pin})


class IndexTests(Base):
    def test_good_index_passes(self):
        c = self.run_check()
        self.assertEqual((c["index"].result, c["index"].code), ("passed", None))

    def test_index_not_a_pin_rejected(self):
        c = self.run_check(ent=entry(platforms=["linux/amd64", "linux/arm64"], pins=("sha256:" + "0" * 64,)))
        self.assertEqual((c["index"].result, c["index"].code), ("failed", "NOT_PINNED"))
        self.assertEqual(combine(self.result)[0], "rejected")

    def test_index_without_platform_rejected(self):
        c = self.run_check(ent=entry(platforms=["linux/amd64", "linux/s390x"]))
        self.assertEqual((c["index"].result, c["index"].code), ("failed", "PLATFORM_MISMATCH"))

    def test_index_names_other_digest_rejected(self):
        c = self.run_check(digests=(AMD64, "sha256:" + "1" * 64))
        self.assertEqual((c["index"].result, c["index"].code), ("failed", "PLATFORM_MISMATCH"))

    def test_amd64_v2_variant_not_counted(self):
        # Only the v2 build is stored for amd64: the plain amd64 manifest is not, so it fails.
        c = self.run_check(digests=(AMD64_V2, ARM64))
        self.assertEqual(c["index"].code, "PLATFORM_MISMATCH")
        # And the v2 entry does not make a second plain amd64 match: the good drop passes.
        self.assertEqual(self.run_check()["index"].result, "passed")

    def test_two_plain_manifests_for_one_platform_rejected(self):
        idx = json.loads(fixture("index-manifest.json"))
        idx["manifests"].append(dict(idx["manifests"][0], digest="sha256:" + "2" * 64))
        data = json.dumps(idx).encode()
        pin = "sha256:" + hashlib.sha256(data).hexdigest()
        c = self.run_check(ent=entry(platforms=["linux/amd64", "linux/arm64"], pins=(pin,)), index=data)
        self.assertEqual(c["index"].code, "PLATFORM_MISMATCH")

    def test_single_manifest_pin_passes(self):
        data = b'{"schemaVersion":2,"mediaType":"application/vnd.oci.image.manifest.v1+json"}'
        pin = "sha256:" + hashlib.sha256(data).hexdigest()
        ent = entry("digest", pins=(pin,))
        c = self.run_check(ent=ent, index=data, digests=(pin,))
        self.assertEqual((c["index"].result, c["index"].code), ("passed", None))
        c = self.run_check(ent=ent, index=data, digests=(AMD64,))
        self.assertEqual(c["index"].code, "PLATFORM_MISMATCH")

    def test_digest_method_passes_without_signature(self):
        ent = entry("digest", platforms=["linux/amd64", "linux/arm64"])
        reg = FakeRegistry()
        c = self.run_check(ent=ent, roles=("index-manifest",), registry=reg)
        self.assertEqual([x.name for x in self.result], ["stored", "index", "catalog-match"])
        self.assertEqual(c["index"].result, "passed")


class SignatureTests(Base):
    def test_good_signature_passes_and_runs_the_spike_argv(self):
        tools = FakeTools()
        c = self.run_check(tools=tools)
        self.assertEqual((c["signature"].result, c["signature"].code), ("passed", None))
        argv = tools.calls[0]
        self.assertEqual(argv[:2], ["cosign", "verify-blob"])
        self.assertIn("--insecure-ignore-tlog", argv)
        self.assertEqual(os.listdir(self.ctx.workdir), [])

    def test_missing_signature_evidence_not_checkable(self):
        c = self.run_check(roles=("index-manifest", "cosign-key"))
        self.assertEqual((c["signature"].result, c["signature"].code), ("not-checkable", "NO_EVIDENCE"))

    def test_cosign_key_sha_mismatch_rejected(self):
        tools = FakeTools()
        c = self.run_check(key=b"a swapped key", tools=tools)
        self.assertEqual((c["signature"].result, c["signature"].code), ("failed", "KEY_MISMATCH"))
        self.assertEqual(tools.calls, [])

    def test_cosign_payload_names_other_digest_rejected(self):
        line = json.loads(fixture("cosign-signature.json"))
        import base64
        payload = base64.b64decode(line["Payload"]).replace(PIN.encode(), AMD64.encode())
        line["Payload"] = base64.b64encode(payload).decode()
        tools = FakeTools()
        c = self.run_check(sig=json.dumps(line).encode(), tools=tools)
        self.assertEqual((c["signature"].result, c["signature"].code), ("failed", "SIGNATURE_INVALID"))
        self.assertEqual(tools.calls, [])

    def test_cosign_verify_fails_rejected(self):
        c = self.run_check(tools=FakeTools(BAD_SIG))
        self.assertEqual((c["signature"].result, c["signature"].code), ("failed", "SIGNATURE_INVALID"))
        # (The fixtures' digests are not stored here, so `stored` fails first; combine the rest.)
        self.assertEqual(combine(self.result[1:]), ("rejected", "SIGNATURE_INVALID"))

    def test_cosign_one_good_line_passes(self):
        good = fixture("cosign-signature.json").strip()
        other = json.loads(good)
        other["Base64Signature"] = "AAAA"
        sig = (json.dumps(other) + "\nnot json\n").encode() + good + b"\n"
        results = iter([BAD_SIG, VERIFIED])

        class Tools(FakeTools):
            def run(self, argv, stdin=None, timeout=None):
                self.calls.append(argv)
                return next(results)

        tools = Tools()
        c = self.run_check(sig=sig, tools=tools)
        self.assertEqual(c["signature"].result, "passed")
        self.assertEqual(len(tools.calls), 2)

    def test_deeply_nested_signature_line_is_junk_not_a_crash(self):
        # json.loads raises RecursionError, which is not a ValueError. It crashed the whole run once.
        deep = "[" * 200000 + "]" * 200000
        self.assertIsNone(check_oci._line_payload(deep))
        payload = base64.b64encode(deep.encode()).decode()
        self.assertIsNone(check_oci._line_payload(json.dumps({"Base64Signature": "AAAA", "Payload": payload})))
        good = fixture("cosign-signature.json").strip()
        c = self.run_check(sig=deep.encode() + b"\n" + good, tools=FakeTools())
        self.assertEqual(c["signature"].result, "passed")

    def test_only_the_first_hundred_signature_lines_are_tried(self):
        good = fixture("cosign-signature.json").strip()
        junk = b"not json\n" * check_oci.MAX_SIGNATURE_LINES
        c = self.run_check(sig=junk + good, tools=FakeTools(BAD_SIG))
        self.assertEqual((c["signature"].result, c["signature"].code), ("failed", "SIGNATURE_INVALID"))
        c = self.run_check(sig=junk[:-len(b"not json\n")] + good, tools=FakeTools())  # the good line is line 100
        self.assertEqual(c["signature"].result, "passed")

    def test_evidence_file_over_the_size_cap_is_bad_map(self):
        item, ctx = make()
        self.addCleanup(lambda: __import__("shutil").rmtree(ctx.workdir, ignore_errors=True))
        found = ev.find(ctx.dm, item)
        ctx.nexus.too_large = {found["cosign-signature"]}
        with self.assertRaises(dmap.MapError) as cm:
            check_oci.check_image(item, BOOTC, ctx)
        self.assertEqual(cm.exception.code, "BAD_MAP")

    def test_junk_signature_line_before_a_good_one_does_not_block(self):
        junk = (1, b"", b"Error: ecdsa: Invalid IEEE_P1363 encoded bytes\n")
        results = iter([junk, VERIFIED])

        class Tools(FakeTools):
            def run(self, argv, stdin=None, timeout=None):
                return next(results)

        good = fixture("cosign-signature.json").strip()
        c = self.run_check(sig=good + b"\n" + good, tools=Tools())
        self.assertEqual(c["signature"].result, "passed")

    def test_cosign_crash_is_a_fault_not_a_verdict(self):
        for result in ((-9, b"", b""), (1, b"", b"Error: loading public key: x"), (0, b"", b"")):
            with self.subTest(result=result):
                with self.assertRaises(tl.ToolError):
                    self.run_check(tools=FakeTools(result))

    def test_no_signature_check_for_the_digest_method(self):
        c = self.run_check(ent=entry("digest", platforms=["linux/amd64", "linux/arm64"]))
        self.assertNotIn("signature", c)


class RoutingTests(Base):
    def test_checks_routes_oci_items_here(self):
        item, ctx = make()
        out = checks.check_group(PID, [item], {PID: BOOTC}, ctx)
        self.assertEqual([c.name for c in out[item.path]], ["stored", "index", "signature", "catalog-match"])

    def test_full_pass_through_check_group_ends_with_a_passed_match(self):
        idx, pin, dig, reg = synthetic()
        ent = entry("digest", platforms=["linux/amd64", "linux/arm64"], pins=(pin,))
        item, ctx = make(index=idx, digests=tuple(dig.values()), registry=reg, roles=("index-manifest",))
        self.addCleanup(lambda: __import__("shutil").rmtree(ctx.workdir, ignore_errors=True))
        out = checks.check_group(PID, [item], {PID: ent}, ctx)[item.path]
        self.assertEqual(combine(out), ("passed", None))
        self.assertEqual((out[-1].name, out[-1].result), ("catalog-match", "passed"))
        self.assertEqual(out[-1].match, {"entry": PID, "by": "digest", "value": pin})


if __name__ == "__main__":
    unittest.main()
