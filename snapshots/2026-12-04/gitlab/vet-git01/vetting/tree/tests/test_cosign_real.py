"""Runs the real cosign on the Task 2 bootc fixtures (story P1-F4-S1).

Skipped unless `cosign` is on PATH, so it runs in the vet-tools image only.
    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import base64
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
sys.path.insert(0, HERE)
import check_oci  # noqa: E402
import tools as tl  # noqa: E402
from test_check_oci import BOOTC, fixture, make  # noqa: E402


@unittest.skipUnless(shutil.which("cosign"), "cosign is not installed (not the vet-tools image)")
class RealCosignTests(unittest.TestCase):
    def signature(self, sig=None):
        item, ctx = make(sig=sig, tools=tl.Tools())
        self.addCleanup(shutil.rmtree, ctx.workdir, True)
        return check_oci.check_image(item, BOOTC, ctx)[2], ctx

    def test_vendor_signature_verifies(self):
        c, ctx = self.signature()
        self.assertEqual((c.result, c.code), ("passed", None), c.detail)
        self.assertEqual(os.listdir(ctx.workdir), [])

    def test_one_payload_byte_flipped_fails(self):
        line = json.loads(fixture("cosign-signature.json"))
        payload = bytearray(base64.b64decode(line["Payload"]))
        i = payload.index(b"almalinux-bootc")  # the docker-reference text; the pinned digest stays
        payload[i] ^= 0x01
        line["Payload"] = base64.b64encode(bytes(payload)).decode()
        c, _ = self.signature(json.dumps(line).encode())
        self.assertEqual((c.result, c.code), ("failed", "SIGNATURE_INVALID"))

    def test_one_signature_byte_flipped_fails(self):
        line = json.loads(fixture("cosign-signature.json"))
        sig = bytearray(base64.b64decode(line["Base64Signature"]))
        sig[-1] ^= 0x01
        line["Base64Signature"] = base64.b64encode(bytes(sig)).decode()
        c, _ = self.signature(json.dumps(line).encode())
        self.assertEqual((c.result, c.code), ("failed", "SIGNATURE_INVALID"))


if __name__ == "__main__":
    unittest.main()
