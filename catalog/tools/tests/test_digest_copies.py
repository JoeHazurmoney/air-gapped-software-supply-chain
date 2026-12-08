"""The seed copies of digests.py must equal catalog/tools/digests.py byte for byte (P2-F9-S1, R1)."""
import os
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(TOOLS))
SEED = os.path.join(ROOT, "lab", "seed")
COPIES = ["dmz-acquire", "intake", "vetting", "release"]


@unittest.skipUnless(os.path.isdir(SEED), "lab/ is not beside catalog/ here")
class DigestCopiesTest(unittest.TestCase):
    def test_copies_match(self):
        with open(os.path.join(TOOLS, "digests.py"), "rb") as f:
            want = f.read()
        for d in COPIES:
            with self.subTest(copy=d):
                with open(os.path.join(SEED, d, "bin", "digests.py"), "rb") as f:
                    self.assertEqual(f.read(), want)


if __name__ == "__main__":
    unittest.main()
