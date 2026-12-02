"""Tests for bin/ocp_isc.py, the image set config and set name for OpenShift promotion (P1-F5-S2).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import glob
import importlib.util
import os
import sys
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import ocp_isc  # noqa: E402

SEED = os.path.dirname(os.path.dirname(HERE))  # .../lab/seed
ACQUIRE_BIN = os.path.join(SEED, "dmz-acquire", "bin")
ACQUIRE = os.path.join(ACQUIRE_BIN, "acquire_ocp.py")
# The runner copies lab/seed and catalog into one folder, so catalog/ sits three levels above tests/.
ENTRIES = os.path.join(os.path.dirname(os.path.dirname(SEED)), "catalog", "entries")
SHA_A, SHA_B, SHA_C = "a" * 64, "b" * 64, "c" * 64


def load_acquire():
    """acquire_ocp.py by path. It stays out of the job's imports: the vetting job ships no DMZ code."""
    sys.path.insert(0, ACQUIRE_BIN)  # for `import ledger`
    try:
        spec = importlib.util.spec_from_file_location("acquire_ocp_for_test", ACQUIRE)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(ACQUIRE_BIN)
    return mod


def ocp_entries():
    out = []
    for path in sorted(glob.glob(os.path.join(ENTRIES, "*.yaml"))):
        with open(path, encoding="utf-8") as f:
            e = yaml.safe_load(f)
        if isinstance(e, dict) and e.get("ecosystem") == "ocp":
            out.append(e)
    return out


class IscTests(unittest.TestCase):
    def test_isc_matches_acquire(self):
        if not (os.path.exists(ACQUIRE) and os.path.isdir(ENTRIES)):
            self.skipTest("no dmz-acquire or catalog here (the vetting project is seeded alone)")
        theirs = load_acquire()
        entries = ocp_entries()
        self.assertTrue(entries, "the catalog has no ocp entry to compare")
        for e in entries:
            with self.subTest(entry=e["id"]):
                self.assertEqual(ocp_isc.build_isc(e), theirs.build_isc(e))

    def test_isc_for_a_pinned_entry(self):
        entry = {"source": {
            "operators": {"catalog": "r.io/redhat/index:v4.22@sha256:" + SHA_A,
                          "packages": [{"name": "op", "channel": "stable", "version": "v1.5.0"}]},
            "additional_images": ["r.io/ubi/min:10@sha256:" + SHA_B]}}
        self.assertEqual(ocp_isc.build_isc(entry), {
            "apiVersion": "mirror.openshift.io/v2alpha1", "kind": "ImageSetConfiguration",
            "mirror": {
                "operators": [{"catalog": "r.io/redhat/index@sha256:" + SHA_A, "packages": [
                    {"name": "op", "channels": [{"name": "stable", "minVersion": "1.5.0", "maxVersion": "1.5.0"}]}]}],
                "additionalImages": [{"name": "r.io/ubi/min@sha256:" + SHA_B}]}})

    def test_bad_ref_is_refused(self):
        with self.assertRaises(ocp_isc.EntryError):
            ocp_isc.build_isc({"source": {"additional_images": ["r.io/ubi/min:10"]}})


class Set12Tests(unittest.TestCase):
    def test_set12_ignores_order(self):
        self.assertEqual(ocp_isc.set12([SHA_A, SHA_B, SHA_C]), ocp_isc.set12([SHA_C, SHA_A, SHA_B]))

    def test_set12_changes_with_any_hash(self):
        base = ocp_isc.set12([SHA_A, SHA_B])
        self.assertNotEqual(base, ocp_isc.set12([SHA_A, SHA_C]))
        self.assertNotEqual(base, ocp_isc.set12([SHA_A]))
        self.assertNotEqual(base, ocp_isc.set12([SHA_A, SHA_B, SHA_C]))

    def test_set12_bytes_are_pinned(self):
        # The value was worked out apart from the code: sha256 of the two hashes joined by one
        # newline, first 12 hex.
        # A change to the sort or the join string changes it and fails here.
        self.assertEqual(ocp_isc.set12([SHA_B, SHA_A]), "5e9ae866add9")


if __name__ == "__main__":
    unittest.main()
