"""Tests for bin/ocp_copied.py, the DMZ's archive helpers copied for the OpenShift step (story P1-F6-S4).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

The bundle build must read an oc-mirror archive the way the DMZ's acquire job reads it, and it ships
no DMZ code. So the helpers are copied, and these tests fail when a copy drifts from the original.
"""
import importlib.util
import inspect
import os
import sys
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import ocp_copied  # noqa: E402

SEED = os.path.dirname(os.path.dirname(HERE))  # .../lab/seed
ACQUIRE_BIN = os.path.join(SEED, "dmz-acquire", "bin")
ACQUIRE = os.path.join(ACQUIRE_BIN, "acquire_ocp.py")
# The runner copies lab/seed and catalog into one folder, so catalog/ sits three levels above tests/.
ENTRIES = os.path.join(os.path.dirname(os.path.dirname(SEED)), "catalog", "entries")
ENTRY = os.path.join(ENTRIES, "ocp-operators.yaml")

HELPERS = ("build_isc", "pinned", "parse_ref", "read_archive", "check_packages", "catalog_objects",
           "mirror_argv", "clean_env", "installed_release")
CONSTANTS = ("REVISION_RE", "CATALOG_RE", "BUNDLE_IMAGE_RE", "REF_RE", "MAX_MAPPING_BYTES",
             "MAX_CATALOG_BYTES", "RELEASE_FILE", "MAPPING_NAME", "MAPPING_RE")


def load_acquire():
    """acquire_ocp.py by path. It stays out of the build's imports: the bundle job ships no DMZ code."""
    sys.path.insert(0, ACQUIRE_BIN)  # for `import ledger`
    try:
        spec = importlib.util.spec_from_file_location("acquire_ocp_for_test", ACQUIRE)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(ACQUIRE_BIN)
    return mod


@unittest.skipUnless(os.path.exists(ACQUIRE), "no dmz-acquire here (the release project is seeded alone)")
class CopiesMatchAcquire(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.theirs = load_acquire()

    def test_copies_match_acquire(self):
        for name in HELPERS:
            with self.subTest(helper=name):
                self.assertEqual(inspect.getsource(getattr(ocp_copied, name)),
                                 inspect.getsource(getattr(self.theirs, name)))
        for name in CONSTANTS:
            with self.subTest(constant=name):
                self.assertEqual(getattr(ocp_copied, name), getattr(self.theirs, name))

    def test_error_class_is_the_acquire_one_under_a_new_name(self):
        self.assertIs(ocp_copied.OcpError, ocp_copied.AcquireError)
        err = ocp_copied.OcpError("BAD_ENTRY", "why")
        self.assertEqual((err.code, str(err)), ("BAD_ENTRY", "why"))
        with self.assertRaises(ocp_copied.OcpError) as cm:
            ocp_copied.parse_ref("not-a-ref")
        self.assertEqual(cm.exception.code, self.theirs.AcquireError("BAD_ENTRY", "").code)

    @unittest.skipUnless(os.path.exists(ENTRY), "no catalog here")
    def test_build_isc_round_trip(self):
        with open(ENTRY, encoding="utf-8") as f:
            entry = yaml.safe_load(f)
        isc = ocp_copied.build_isc(entry)
        self.assertTrue(isc["mirror"]["operators"], "the ocp-operators entry has no operators to compare")
        self.assertEqual(isc, self.theirs.build_isc(entry))


if __name__ == "__main__":
    unittest.main()
