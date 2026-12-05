"""Tests for the disk check that run.sh sources (catalog/sizing/disk-check.sh), with df and stat
stubbed on PATH. Needs bash (the acquire-tools image has it). Issue #46."""
import os
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                      "sizing", "disk-check.sh")
GIB = 1024 ** 3


@unittest.skipUnless(shutil.which("bash"), "bash not available")
class TestDiskCheck(unittest.TestCase):
    def check(self, image_bytes, avail_scratch, avail_graph, dev_scratch="1", dev_graph="2"):
        """Runs check_disk with stubs. avail_* is what df prints on its last line."""
        with tempfile.TemporaryDirectory() as d:
            for name, body in {
                "df": 'case "$3" in /scratch) echo Avail; echo "%s";; *) echo Avail; echo "%s";; esac' % (avail_scratch, avail_graph),
                "stat": 'case "$3" in /scratch) echo %s;; *) echo %s;; esac' % (dev_scratch, dev_graph),
            }.items():
                path = os.path.join(d, name)
                with open(path, "w") as f:
                    f.write("#!/bin/sh\n" + body + "\n")
                os.chmod(path, 0o755)
            p = subprocess.run(["bash", "-c", f'. "{SCRIPT}"; check_disk "$1" /scratch /graph', "x", str(image_bytes)],
                               env={"PATH": d + os.pathsep + os.environ["PATH"]}, capture_output=True, text=True)
        return p.returncode, p.stderr

    def test_enough_room_passes(self):
        self.assertEqual(self.check(GIB, 50 * GIB, 50 * GIB)[0], 0)

    def test_not_enough_room_refused(self):
        code, err = self.check(GIB, 1 * GIB, 50 * GIB)
        self.assertEqual(code, 1)
        self.assertIn("not enough disk", err)

    def test_non_numeric_avail_refused(self):
        for bad in ("-", "Avail", ""):
            code, err = self.check(GIB, bad, 50 * GIB)
            self.assertEqual(code, 1, bad)
            self.assertIn("cannot read free space", err)
        self.assertEqual(self.check(GIB, 50 * GIB, "-")[0], 1)

    def test_image_bytes_zero_or_junk_refused(self):
        for bad in ("0", "", "abc"):
            code, err = self.check(bad, 50 * GIB, 50 * GIB)
            self.assertEqual(code, 1, bad)
            self.assertIn("image size", err)

    def test_shared_filesystem_needs_the_sum(self):
        need = 3 * GIB + 2 * GIB  # image of 1 GiB
        # Each dir alone has enough, but one shared pool does not cover both.
        code, err = self.check(GIB, int(need * 1.5), int(need * 1.5), dev_scratch="7", dev_graph="7")
        self.assertEqual(code, 1)
        self.assertIn("share a filesystem", err)
        # The same free space on two filesystems passes.
        self.assertEqual(self.check(GIB, int(need * 1.5), int(need * 1.5), dev_scratch="7", dev_graph="8")[0], 0)
        # Enough for the sum on one filesystem passes.
        self.assertEqual(self.check(GIB, need * 2, need * 2, dev_scratch="7", dev_graph="7")[0], 0)


if __name__ == "__main__":
    unittest.main()
