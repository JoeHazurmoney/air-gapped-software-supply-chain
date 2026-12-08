"""Tests for digests.py (story P2-F9-S1, task R1). Run: python -m unittest discover -s catalog/tools/tests"""
import builtins
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import digests  # noqa: E402

# FIPS 180 test values for the message "abc"
ABC256 = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
ABC384 = ("cb00753f45a35e8bb5a03d699ac65007272c32ab0eded1631a8b605a43ff5bed"
          "8086072ba1e7cc2358baeca134c825a7")
ABC512 = ("ddaf35a193617abacc417349ae20413112e6fa4e89a97ea20a9eeee64b55d39a"
          "2192992a274fc1a836ba3c23a3feebbd454d4423643ce80e2a9ac94fa54ca49f")


class DigestsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.abc = self.write("abc.bin", b"abc")

    def write(self, name, data):
        path = os.path.join(self.tmp.name, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_hash_file_known_values(self):
        got = digests.hash_file(self.abc, ["sha384", "sha512"])
        self.assertEqual(got, {"sha256": ABC256, "sha384": ABC384, "sha512": ABC512})

    def test_hash_file_opens_once(self):
        real_open = builtins.open
        with mock.patch("builtins.open", side_effect=real_open) as m:
            digests.hash_file(self.abc, ["sha384", "sha512"])
        self.assertEqual(m.call_count, 1)

    def test_check_passes(self):
        digests.check(self.abc, ABC256, {"sha384": ABC384})

    def test_check_sha384_mismatch(self):
        bad = ABC384[:-1] + ("0" if ABC384[-1] != "0" else "1")
        with self.assertRaises(digests.DigestError) as cm:
            digests.check(self.abc, ABC256, {"sha384": bad})
        self.assertEqual(cm.exception.code, "DIGEST_MISMATCH")
        self.assertIn("sha384", cm.exception.detail)

    def test_check_sha256_mismatch(self):
        with self.assertRaises(digests.DigestError) as cm:
            digests.check(self.abc, "0" * 64, {"sha384": ABC384})
        self.assertEqual(cm.exception.code, "DIGEST_MISMATCH")
        self.assertIn("sha256", cm.exception.detail)

    def test_validate_rejects_bad_input(self):
        bad = [
            {},
            {"sha3_384": ABC384},
            {"md5": "0" * 32},
            {"sha384": ABC384.upper()},
            {"sha384": ABC384[:-1]},
            {"sha384": 12345},
        ]
        for d in bad:
            with self.subTest(d=d):
                with self.assertRaises(digests.DigestError) as cm:
                    digests.validate(d)
                self.assertEqual(cm.exception.code, "DIGEST_UNSUPPORTED")
        digests.validate({"sha384": ABC384, "sha512": ABC512})

    def test_parse_policy(self):
        self.assertEqual(digests.parse_policy(os.path.join(self.tmp.name, "none.yaml")), [])
        cases = [("extra_digests: []\n", []), ("extra_digests: [sha384]\n", ["sha384"])]
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(digests.parse_policy(self.write("p.yaml", text.encode())), want)
        for text in ["extra_digests: [md5]\n", "extra_digests: [sha256]\n",
                     "extra_digests: [sha384, sha384]\n", "extra_digests: sha384\n"]:
            with self.subTest(text=text):
                with self.assertRaises(digests.DigestError) as cm:
                    digests.parse_policy(self.write("p.yaml", text.encode()))
                self.assertEqual(cm.exception.code, "DIGEST_UNSUPPORTED")

    def test_parse_policy_empty_file_means_no_extras(self):
        self.assertEqual(digests.parse_policy(self.write("p.yaml", b"")), [])

    def test_parse_policy_not_a_mapping(self):
        for text in ["- sha384\n", "just text\n"]:
            with self.subTest(text=text):
                with self.assertRaises(digests.DigestError) as cm:
                    digests.parse_policy(self.write("p.yaml", text.encode()))
                self.assertEqual(cm.exception.code, "DIGEST_UNSUPPORTED")

    def test_parse_policy_non_string_entry(self):
        for text in ["extra_digests: [[a]]\n", "extra_digests: [{}]\n", "extra_digests: [5]\n"]:
            with self.subTest(text=text):
                with self.assertRaises(digests.DigestError) as cm:
                    digests.parse_policy(self.write("p.yaml", text.encode()))
                self.assertEqual(cm.exception.code, "DIGEST_UNSUPPORTED")


if __name__ == "__main__":
    unittest.main()
