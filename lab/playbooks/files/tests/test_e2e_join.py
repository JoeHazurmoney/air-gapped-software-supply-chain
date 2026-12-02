"""Tests for e2e_join.py (P1-F2-S7). Run in the job images on the PXE VM: run-tests.sh helpers.

fixtures/e2e/run-good/ is one whole run: six drops (oci, rpm, raw, feed, ocp, catalog), the entries
they came from, an older raw drop that holds one skipped pin, and the catalog drop's import record.
The record shapes are the ones the acquire and intake code writes. Each test copies the folder and
breaks one thing.
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))

import e2e_join as ej  # noqa: E402

GOOD = os.path.join(HERE, "fixtures", "e2e", "run-good")
RUN = "drop-20261128-57-"
OTHER_COMMIT = "1" * 40


def jload(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def jsave(path, data):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")


class JoinCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.join(self.tmp.name, "run")
        shutil.copytree(GOOD, self.dir)

    def p(self, *parts):
        return os.path.join(self.dir, *parts)

    def drop(self, eco):
        return self.p("drops", RUN + eco)

    def resync(self, eco):
        """Make SHA256SUMS and intake.json agree with the record files again, so only the break a test makes shows."""
        base = self.drop(eco)
        sums = os.path.join(base, "SHA256SUMS")
        keep = []
        with open(sums, encoding="utf-8") as f:
            for line in f.read().splitlines():
                digest, _, path = line.partition("  ")
                if path.startswith("records/"):
                    if not os.path.isfile(os.path.join(base, *path.split("/"))):
                        continue
                    with open(os.path.join(base, *path.split("/")), "rb") as r:
                        digest = hashlib.sha256(r.read()).hexdigest()
                keep.append("%s  %s" % (digest, path))
        listed = {ln.split("  ", 1)[1] for ln in keep}
        for folder, _dirs, files in os.walk(os.path.join(base, "records")):
            for name in sorted(files):   # a record file added by the test
                full = os.path.join(folder, name)
                rel = "records/" + os.path.relpath(full, os.path.join(base, "records")).replace(os.sep, "/")
                if rel not in listed:
                    with open(full, "rb") as r:
                        keep.append("%s  %s" % (hashlib.sha256(r.read()).hexdigest(), rel))
        with open(sums, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(keep) + "\n")
        with open(sums, "rb") as f:
            self.set_intake(eco, sums_sha256=hashlib.sha256(f.read()).hexdigest())

    def set_intake(self, eco, **fields):
        path = os.path.join(self.drop(eco), "intake.json")
        data = jload(path)
        data.update(fields)
        jsave(path, data)

    def edit_record(self, eco, rel, **fields):
        path = os.path.join(self.drop(eco), *rel.split("/"))
        data = jload(path)
        data.update(fields)
        jsave(path, data)
        self.resync(eco)

    def edit_sent(self, eco, **fields):
        path = self.p("sent", RUN + eco + ".json")
        data = jload(path)
        data.update(fields)
        jsave(path, data)

    def breaks(self):
        return ej.check(self.dir)

    def rules(self):
        return sorted(b.rule for b in self.breaks())


class GoodRunTests(JoinCase):
    def test_good_run_has_no_breaks(self):
        self.assertEqual(self.breaks(), [])

    def test_skip_with_older_ledger_record_is_covered(self):
        # old-tool is in no drop of this run; the older ledger file has its pin
        self.assertTrue(os.path.isfile(self.p("sent", "drop-20261120-31-raw.json")))
        self.assertEqual(self.breaks(), [])

    def test_older_ledger_records_are_not_checked_for_records(self):
        self.assertFalse(os.path.isdir(self.p("drops", "drop-20261120-31-raw")))
        self.assertEqual(self.breaks(), [])


class CoverageTests(JoinCase):
    def test_pin_in_no_ledger_is_uncovered(self):
        os.remove(self.p("sent", "drop-20261120-31-raw.json"))
        got = self.breaks()
        self.assertEqual([b.rule for b in got], ["UNCOVERED"])
        self.assertEqual(got[0].subject, "old-tool")

    def test_whole_repo_entry_with_no_pins_is_uncovered(self):
        self.edit_sent("rpm", pins=[p for p in jload(self.p("sent", RUN + "rpm.json"))["pins"] if p["id"] != "baseos-snap"])
        got = self.breaks()
        self.assertIn(("UNCOVERED", "baseos-snap"), [(b.rule, b.subject) for b in got])

    def test_feed_missing_from_this_runs_feed_record_is_uncovered(self):
        self.edit_sent("feed", feeds=[])
        self.assertIn("UNCOVERED", self.rules())


class RecordTests(JoinCase):
    def test_sent_pin_without_record_is_a_break(self):
        os.remove(os.path.join(self.drop("raw"), "records", "raw", "syft--syft.tgz.json"))
        self.resync("raw")
        got = self.breaks()
        self.assertEqual([b.rule for b in got], ["NO_RECORD"])
        self.assertIn("syft", got[0].subject)

    def test_feed_file_without_record_is_a_break(self):
        os.remove(os.path.join(self.drop("feed"), "records", "feed", "clamav-db--daily.cvd.json"))
        self.resync("feed")
        got = self.breaks()
        self.assertEqual([b.rule for b in got], ["NO_RECORD"])
        self.assertIn("daily.cvd", got[0].subject)

    def test_two_records_for_one_pin_is_a_break(self):
        base = os.path.join(self.drop("raw"), "records", "raw")
        shutil.copy(os.path.join(base, "syft--syft.tgz.json"), os.path.join(base, "syft--again.json"))
        self.resync("raw")
        got = self.breaks()
        self.assertEqual(sorted(b.rule for b in got), ["EXTRA_RECORD"])

    def test_epoch_colon_in_an_rpm_pin_matches_its_record(self):
        # the pin is rpm:<repo>:1:bar-2-1...; a record for bar without the epoch is not that package
        self.edit_record("rpm", "records/rpm/app-rpm--bar-2-1.el10.noarch.json", nevra="bar-2-1.el10.noarch")
        got = self.breaks()
        self.assertEqual(sorted(b.rule for b in got), ["NO_RECORD", "STRAY_RECORD"])

    def test_record_for_no_sent_pin_is_stray(self):
        base = os.path.join(self.drop("raw"), "records", "raw")
        rec = jload(os.path.join(base, "syft--syft.tgz.json"))
        rec["source_url"] = "https://example.com/other.tgz"
        rec["digest"] = "sha256:" + "b" * 64
        jsave(os.path.join(base, "other--other.tgz.json"), rec)
        self.resync("raw")
        got = self.breaks()
        self.assertEqual([b.rule for b in got], ["STRAY_RECORD"])
        self.assertIn("other--other.tgz.json", got[0].subject)

    def test_evidence_with_no_sent_owner_is_stray(self):
        path = "records/rpm/app-rpm--gpg-key.json"
        self.edit_record("rpm", path, product_id="nobody-sent-this")
        got = self.breaks()
        self.assertEqual([b.rule for b in got], ["STRAY_RECORD"])
        self.assertIn("app-rpm--gpg-key.json", got[0].subject)

    def test_evidence_for_the_wrong_kind_is_stray(self):
        self.edit_record("rpm", "records/rpm/app-rpm--gpg-key.json", evidence_for="oci")
        self.assertEqual(self.rules(), ["STRAY_RECORD"])

    def test_evidence_and_metadata_of_a_whole_repo_entry_are_not_stray(self):
        # baseos-snap's key and repomd records are there because the entry is whole-repo
        self.assertEqual(self.breaks(), [])


class CommitTests(JoinCase):
    def test_wrong_catalog_commit_in_record_and_ledger(self):
        self.edit_record("raw", "records/raw/syft--syft.tgz.json", catalog_commit=OTHER_COMMIT)
        self.edit_sent("oci", catalog_commit=OTHER_COMMIT)
        got = self.breaks()
        self.assertEqual([b.rule for b in got], ["WRONG_COMMIT", "WRONG_COMMIT"])
        self.assertEqual(sorted(b.subject for b in got),
                         sorted(["sent/%soci.json" % RUN, RUN + "raw/records/raw/syft--syft.tgz.json"]))


class IntakeTests(JoinCase):
    def test_drop_not_loaded(self):
        self.set_intake("oci", status="rejected", reasons=[{"code": "MISSING_FILE"}])
        got = self.breaks()
        self.assertEqual([b.rule for b in got], ["NOT_LOADED"])
        self.assertIn("MISSING_FILE", got[0].detail)

    def test_drop_with_no_intake_record_is_not_loaded(self):
        os.remove(os.path.join(self.drop("ocp"), "intake.json"))
        self.assertEqual(self.rules(), ["NOT_LOADED"])

    def test_sums_sha256_mismatch(self):
        self.set_intake("rpm", sums_sha256="0" * 64)
        self.assertEqual(self.rules(), ["SUMS_MISMATCH"])

    def test_record_file_hash_not_in_sums(self):
        path = os.path.join(self.drop("raw"), "records", "raw", "syft--syft.tgz.json")
        data = jload(path)
        data["size_bytes"] = 1
        jsave(path, data)   # no resync: the line in SHA256SUMS is now stale
        got = self.breaks()
        self.assertEqual([b.rule for b in got], ["RECORD_NOT_IN_SUMS"])

    def test_record_file_missing_from_sums(self):
        sums = os.path.join(self.drop("ocp"), "SHA256SUMS")
        with open(sums, encoding="utf-8") as f:
            lines = [ln for ln in f.read().splitlines() if "records/" not in ln]
        with open(sums, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        with open(sums, "rb") as f:
            self.set_intake("ocp", sums_sha256=hashlib.sha256(f.read()).hexdigest())
        self.assertEqual(self.rules(), ["RECORD_NOT_IN_SUMS"])


class ImportTests(JoinCase):
    def test_no_import_record_for_catalog_drop(self):
        os.remove(self.p("imports", RUN + "catalog.json"))
        got = self.breaks()
        self.assertEqual([b.rule for b in got], ["NO_IMPORT"])

    def test_import_of_another_commit(self):
        path = self.p("imports", RUN + "catalog.json")
        data = jload(path)
        data["dmz_commit"] = OTHER_COMMIT
        jsave(path, data)
        self.assertEqual(self.rules(), ["NO_IMPORT"])

    def test_refused_import(self):
        path = self.p("imports", RUN + "catalog.json")
        data = jload(path)
        data["status"] = "refused"
        jsave(path, data)
        self.assertEqual(self.rules(), ["NO_IMPORT"])

    def test_no_change_import_is_fine(self):
        path = self.p("imports", RUN + "catalog.json")
        data = jload(path)
        data["status"] = "no-change"
        jsave(path, data)
        self.assertEqual(self.breaks(), [])

    def test_run_with_no_catalog_drop(self):
        os.remove(self.p("sent", RUN + "catalog.json"))
        shutil.rmtree(self.drop("catalog"))
        self.assertEqual(self.rules(), ["NO_IMPORT"])


class BadInputTests(JoinCase):
    def test_missing_merge_json_is_bad_input(self):
        os.remove(self.p("merge.json"))
        with self.assertRaises(ej.RunError):
            ej.check(self.dir)

    def test_invalid_sent_record_is_bad_input(self):
        jsave(self.p("sent", "drop-20261128-57-oci.json"), {"drop": "nope"})
        with self.assertRaises(ej.RunError):
            ej.check(self.dir)

    def test_unparsable_record_is_bad_input(self):
        with open(os.path.join(self.drop("oci"), "records", "oci", "img--0000000000000001.json"), "w") as f:
            f.write("{not json")
        with self.assertRaises(ej.RunError):
            ej.check(self.dir)


class CliTests(JoinCase):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = ej.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_cli_exit_codes_and_lines(self):
        rc, out, _ = self.run_cli(["check", self.dir])
        self.assertEqual(rc, 0)
        self.assertEqual(out, "JOIN OK\n")
        self.assertEqual(jload(self.p("join.json")), {"ok": True, "breaks": []})

        self.set_intake("oci", status="rejected", reasons=[{"code": "MISSING_FILE"}])
        rc, out, _ = self.run_cli(["check", self.dir])
        self.assertEqual(rc, 1)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("BREAK NOT_LOADED "), lines)
        self.assertEqual(lines[-1], "JOIN 1 breaks")
        data = jload(self.p("join.json"))
        self.assertFalse(data["ok"])
        self.assertEqual(data["breaks"][0]["rule"], "NOT_LOADED")

    def test_cli_exit_2_on_bad_input_and_no_join_json(self):
        os.remove(self.p("merge.json"))
        rc, out, err = self.run_cli(["check", self.dir])
        self.assertEqual(rc, 2)
        self.assertEqual(out, "")
        self.assertIn("merge.json", err)
        self.assertFalse(os.path.exists(self.p("join.json")))

    def test_cli_exit_2_on_usage_error(self):
        rc, _, _ = self.run_cli([])
        self.assertEqual(rc, 2)

    def test_break_lines_are_one_line_each(self):
        self.set_intake("oci", status="rejected", reasons=[{"code": "A\nB"}])
        _, out, _ = self.run_cli(["check", self.dir])
        self.assertEqual(len([ln for ln in out.splitlines() if ln.startswith("BREAK")]), 1)


class MatchTests(unittest.TestCase):
    def test_oci_pin_matches_repo_and_digest(self):
        d = "sha256:" + "a" * 64
        pin = {"id": "img", "key": "oci:registry.example/app@%s:linux/amd64" % d}
        good = {"ecosystem": "oci", "digest": d, "source_url": "docker://registry.example/app@" + d}
        other_repo = dict(good, source_url="docker://registry.example/other@" + d)
        other_digest = dict(good, digest="sha256:" + "b" * 64)
        self.assertEqual(ej.match(pin, "oci", [good, other_repo, other_digest]), [good])

    def test_raw_url_with_a_port_matches(self):
        pin = {"id": "x", "key": "raw:https://h.example:8443/f.tgz:" + "c" * 64}
        rec = {"ecosystem": "raw", "source_url": "https://h.example:8443/f.tgz", "digest": "sha256:" + "c" * 64}
        self.assertEqual(ej.match(pin, "raw", [rec]), [rec])

    def test_a_key_of_another_kind_matches_nothing(self):
        pin = {"id": "x", "key": "raw:https://h.example/f.tgz:" + "c" * 64}
        rec = {"ecosystem": "raw", "source_url": "https://h.example/f.tgz", "digest": "sha256:" + "c" * 64}
        self.assertEqual(ej.match(pin, "oci", [rec]), [])


if __name__ == "__main__":
    unittest.main()
