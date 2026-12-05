"""Runs the real syft, the real Trivy and the real page over a tiny image and a tiny RPM tree (story P1-F4-S5).

Skipped unless `syft` and `trivy` are on PATH, so it runs in the vet-tools image only.
    python -m unittest discover -s tests -v       # in lab/seed/vetting

It proves one thing: no path of the job reaches a file the job stores. The job's folder here has a name
no real path has (`zz-jobpath-<hex>-`), so if it shows in any written file, a tool or our code let a
job path through. The files checked are the ones that leave the job: the gzipped SBOMs and scan
reports (job artifacts), and the page and secrets.json (the `vetting` branch). Every file is read
whole, and the gzip ones are unzipped first.

Real grype is not run. It needs a vulnerability database, which can not be made offline here, so a
stand-in for its process writes a document shaped like grype's, with the job paths grype puts there:
`source.target.userInput` is `sbom:` and the SBOM's path, and `descriptor` names the database cache.
Everything else is real: sbom.Grype reads that document and neutralises it, as it does in the job.
"""
import gzip
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import sbom  # noqa: E402
import vuln_db  # noqa: E402
from test_analyse import DROP, FEED, ROWS, RPM_SHA, SHA_A, Rig, image_item, rpm_item  # noqa: E402
from test_trivy_real import make_layout  # noqa: E402

GZIP_MAGIC = bytes([0x1F, 0x8B])
NEEDS_TOOLS = unittest.skipUnless(shutil.which("syft") and shutil.which("trivy"),
                                  "syft and trivy are not installed (not the vet-tools image)")


class FakeGrypeProcess(sbom.Grype):
    """The real sbom.Grype, with the grype process replaced by one that writes a document like its own.

    The document carries the job paths a real grype writes: `source.target.userInput` and the cache
    folder in `descriptor`. It has no findings, so the scan is clean.
    """

    def _exec(self, argv, extra_env=None):
        target = next(a for a in argv if a.startswith("sbom:"))
        out = next(a for a in argv if a.startswith("json=")).split("=", 1)[1]
        doc = {"matches": [], "ignoredMatches": [],
               "source": {"type": "sbom", "target": {"userInput": target, "type": "file"}},
               "distro": {"name": "almalinux", "version": "10.0"},
               "descriptor": {"name": "grype", "version": "0.0-test",
                              "configuration": {"db": {"cache-dir": (extra_env or {}).get("GRYPE_DB_CACHE_DIR"),
                                                       "auto-update": False}}}}
        with open(out, "w", encoding="utf-8") as f:
            json.dump(doc, f)


def files_under(*roots):
    for root in roots:
        for base, _, names in os.walk(root):
            for name in names:
                yield os.path.join(base, name)


def readable(path):
    """The file's bytes, and what a gzip file holds, so a path inside a .gz is found too."""
    with open(path, "rb") as f:
        data = f.read()
    return [data, gzip.decompress(data)] if data[:2] == GZIP_MAGIC else [data]


@NEEDS_TOOLS
class RealToolOutputTests(unittest.TestCase):
    def setUp(self):
        self.said = []
        self.mark = "zz-jobpath-%s-" % secrets.token_hex(6)
        self.tmp = tempfile.mkdtemp(prefix=self.mark)
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.token = "ghp_" + secrets.token_hex(18)
        self.art = os.path.join(self.tmp, "artifacts")
        layout = os.path.join(self.tmp, "layout")
        os.makedirs(layout)
        make_layout(layout, {
            "etc/os-release": b'ID=almalinux\nVERSION_ID="10.0"\nNAME="AlmaLinux"\n',
            "usr/lib/python3.12/site-packages/foo-1.0.dist-info/METADATA":
                b"Metadata-Version: 2.1\nName: foo\nVersion: 1.0\n",
            "app/config.env": ("GITHUB_TOKEN=%s\n" % self.token).encode()})
        db = vuln_db.VulnDb(FEED, "ab" * 32, "2026-11-21T06:20:06Z", "v6.1.10", "/db/vulnerability.db",
                            frozenset(ROWS), os.path.join(self.tmp, "grype-db"), "NO_OFFLINE_CHECK")
        self.rig = Rig(self.tmp, db=db)
        an = self.rig.analysing
        an._cls = {"syft": sbom.Syft, "grype": FakeGrypeProcess, "trivy": sbom.TrivySecrets}
        an._run, an._room, an._oom = subprocess.run, (lambda: 10 ** 6), (lambda: (0, 0))
        an.mode = "switches"
        an.registry.copy_oci = lambda repo, digest, dest, policy, name=None: shutil.copytree(layout, dest)
        an._unpack = self.unpack

    @staticmethod
    def unpack(rpm, dest):
        folder = os.path.join(dest, "usr", "lib", "python3.12", "site-packages", "bar-2.0.dist-info")
        os.makedirs(folder)
        with open(os.path.join(folder, "METADATA"), "w") as f:
            f.write("Metadata-Version: 2.1\nName: bar\nVersion: 2.0\n")
        return {"files": 1, "dirs": 1, "bytes": 3, "cut": False, "unreadable": False}

    def run_job(self):
        """The image and the RPM through the real tools and the real page -> (analyses, the page's folder)."""
        analyses = self.rig.run([image_item(), rpm_item()])
        for sha in (SHA_A, RPM_SHA):
            self.assertEqual((analyses[sha].status, analyses[sha].code), ("ok", None), analyses[sha].detail)
        self.rig.analysing.write_reports(DROP, analyses, self.art, say=self.said.append)
        return analyses

    def stored_text(self, analyses):
        """Everything the job stores or logs, as (where, text): the files, the records' fields and the log."""
        out = []
        for path in files_under(self.art, self.rig.analysing.branch_root(DROP)):
            for data in readable(path):
                out.append((path, data.decode("utf-8", "replace")))
        for sha, a in analyses.items():
            fields = {k: v for k, v in vars(a).items() if k != "files"}
            out.append(("fields of " + sha[:12], json.dumps(fields, default=str)))
        out.append(("the log", "\n".join(self.said)))
        return out

    def leaks(self, analyses):
        return sorted({where for where, text in self.stored_text(analyses) if self.mark in text})

    def test_no_job_path_in_real_tool_outputs(self):
        analyses = self.run_job()
        self.assertEqual(self.leaks(analyses), [])
        # The same check on the whole text, with the job's own folders as other names for the same leak.
        for where, text in self.stored_text(analyses):
            for banned in (self.tmp, "stage/oci", "/analyse/", self.token):
                self.assertNotIn(banned, text, where)

    def test_the_sboms_name_the_subject_by_its_digest(self):
        self.run_job()
        for sha in (SHA_A, RPM_SHA):
            for name in ("spdx.json.gz", "cyclonedx.json.gz"):
                text = readable(os.path.join(self.art, "reports", DROP, sha, name))[-1]  # the unzipped bytes
                self.assertIn("vet-" + sha[:12], text.decode("utf-8"), "%s of %s" % (name, sha[:12]))
        page = os.path.join(self.rig.analysing.branch_root(DROP), "reports", DROP, "index.html")
        with open(page, encoding="utf-8") as f:
            self.assertIn("vet-" + SHA_A[:12], f.read())

    def test_the_check_has_teeth_the_real_syft_names_the_folder_without_the_flag(self):
        # With no source name, syft calls the root package after its source folder. If this test ever
        # fails, syft no longer does that, and the test above shows only that nothing leaks.
        with mock.patch.object(sbom, "source_name", lambda sha: None):
            analyses = self.run_job()
        self.assertTrue(self.leaks(analyses), "the real syft left no job path without --source-name")


if __name__ == "__main__":
    unittest.main()
