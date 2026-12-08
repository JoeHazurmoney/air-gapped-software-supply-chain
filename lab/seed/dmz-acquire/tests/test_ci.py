"""The acquire and catalog CI files (P1-F2-S8, Task 6).

Both are loaded with yaml.safe_load, so the files may use anchors and merge keys
but no custom tags such as !reference.
"""
import fnmatch
import json
import os
import re
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ACQUIRE_CI = os.path.join(HERE, "..", ".gitlab-ci.yml")
CATALOG_CI = os.path.join(HERE, "..", "..", "dmz-catalog", ".gitlab-ci.yml")
VET_CATALOG_CI = os.path.join(HERE, "..", "..", "catalog", ".gitlab-ci.yml")
INTAKE_CI = os.path.join(HERE, "..", "..", "intake", ".gitlab-ci.yml")
ECOS = ["oci", "rpm", "raw", "feed", "ocp", "catalog"]
# The first line of each drop job's before_script and of unit-tests' script (#50).
# It says which secrets the job holds, and never a value. Task 4 greps job logs for it.
SECRET_REPORT = (
    'for v in RH_PULL_SECRET_B64 INTAKE_TOKEN; do if [ -n "$(printenv "$v")" ]; then '
    'echo "SECRET_SCOPE $CI_JOB_NAME $v=set"; else echo "SECRET_SCOPE $CI_JOB_NAME $v=unset"; fi; done'
)


def load(path):
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def flat(script):
    """A job's script as a list of strings (nested lists are flattened)."""
    out = []
    for item in script:
        if isinstance(item, list):
            out.extend(flat(item))
        else:
            out.append(str(item))
    return out


def job_text(job):
    """before_script and script, one string per line, in run order."""
    lines = []
    for key in ("before_script", "script"):
        for item in flat(job.get(key, [])):
            lines.extend(item.splitlines())
    return lines


def skip_unless_exists(testcase, path, why):
    """The seeded acquire project holds only this folder, so tests that read
    other seed folders must skip there rather than fail unit-tests."""
    if not os.path.exists(path):
        testcase.skipTest(why)


def first(lines, pattern):
    """Index of the first line matching the regex, or None."""
    for i, line in enumerate(lines):
        if re.search(pattern, line):
            return i
    return None


class AcquireCiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ci = load(ACQUIRE_CI)

    def test_jobs_with_resource_groups(self):
        for eco in ECOS:
            job = self.ci["acquire-" + eco]
            self.assertEqual(job["resource_group"], "acquire-" + eco)
            self.assertEqual(job["stage"], "acquire")

    def test_catalog_job_full_clone(self):
        # The enclave checks ancestry, so acquire-catalog clones in full. The other jobs stay at depth 1.
        text = "\n".join(job_text(self.ci["acquire-catalog"]))
        self.assertIn("${CATALOG_DEPTH:+--depth $CATALOG_DEPTH}", text)
        self.assertNotIn("--depth 1", text)
        self.assertEqual(self.ci["variables"]["CATALOG_DEPTH"], "1")
        self.assertEqual(self.ci["acquire-catalog"]["variables"]["CATALOG_DEPTH"], "")
        for eco in ECOS[:-1]:   # the other jobs keep the global depth
            self.assertNotIn("CATALOG_DEPTH", self.ci["acquire-" + eco]["variables"])

    def test_catalog_job_environment(self):
        self.assertEqual(self.ci["acquire-catalog"]["environment"], {"name": "drop/catalog", "action": "prepare"})

    def test_catalog_job_variables(self):
        v = self.ci["acquire-catalog"]["variables"]
        self.assertEqual(v["ECO"], "catalog")
        self.assertEqual(v["ACQUIRE_PY"], "acquire_catalog.py")
        self.assertEqual(v["ACQUIRE_ONLY"], "")

    def test_catalog_job_extra(self):
        job = self.ci["acquire-catalog"]
        lines = job_text(job)
        self.assertIn("git --version", lines)
        text = "\n".join(lines)
        self.assertIn("ACQUIRE_EXTRA=", text)
        self.assertIn("--repo /tmp/catalog", text)
        self.assertIn("--source-url https://${CI_SERVER_HOST}/${CATALOG_PROJECT}.git", text)
        self.assertNotIn("CI_JOB_TOKEN", "\n".join(job["before_script"]))

    def test_rpm_raw_and_feed_get_the_digest_policy_flag(self):
        # P2-F9-S1 R5: the two scripts that write extra digests read the catalog clone's policy file.
        flag = "--digest-policy /tmp/catalog/catalog/digests.yaml"
        for eco in ("rpm", "raw", "feed"):
            text = "\n".join(job_text(self.ci["acquire-" + eco]))
            self.assertIn("ACQUIRE_EXTRA=", text, eco)
            extra = [l for l in text.splitlines() if "ACQUIRE_EXTRA=" in l]
            self.assertTrue(any(flag in l for l in extra), eco)
        for eco in ("oci", "ocp", "catalog"):   # the other scripts do not take the flag
            self.assertNotIn("--digest-policy", "\n".join(job_text(self.ci["acquire-" + eco])), eco)

    def test_work_folder_is_not_the_clone(self):
        # acquire_catalog.py deletes its --work folder, so it must never be the catalog clone.
        text = "\n".join(job_text(self.ci[".acquire"]))
        self.assertIn("--work /tmp/work-$ECO", text)
        self.assertNotIn("--work /tmp/$ECO", text)

    def test_no_seal_stage_or_job(self):
        self.assertNotIn("seal-drop", self.ci)
        self.assertNotIn("seal", self.ci["stages"])

    def test_variables(self):
        v = self.ci["variables"]
        self.assertEqual(v["RESEND"], "")
        self.assertEqual(v["ACQUIRE_ONLY_FEED"], "")
        self.assertEqual(v["DROP_PUSH"], "true")

    def test_workflow_accepts_pipeline_only_on_protected_main(self):
        rules = self.ci["workflow"]["rules"]
        self.assertEqual(len(rules), 1)
        cond = " ".join(rules[0]["if"].split())
        for source in ("schedule", "web", "pipeline"):
            self.assertIn('$CI_PIPELINE_SOURCE == "%s"' % source, cond)
        self.assertIn("$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH", cond)
        self.assertIn('$CI_COMMIT_REF_PROTECTED == "true"', cond)

    def test_artifacts(self):
        for eco in ECOS:
            art = self.ci["acquire-" + eco]["artifacts"]
            self.assertEqual(art["when"], "always")
            self.assertEqual(art["expire_in"], "60 days")
            paths = [p.replace("$ECO", eco) for p in art["paths"]]
            for path in ("records/", "part-%s.json" % eco, "pins-%s.json" % eco, "SHA256SUMS"):
                self.assertIn(path, paths)

    def test_ci_artifacts_cover_evidence_records(self):
        # Evidence records live in records/<eco>/ (#57), so the artifact path records/ already
        # carries them. The evidence files go in the drop; drop.py part scans the whole drop folder.
        for eco in ECOS[:-1]:
            self.assertIn("records/", self.ci["acquire-" + eco]["artifacts"]["paths"])
        text = "\n".join(job_text(self.ci[".acquire"]))
        self.assertIn("python3 bin/drop.py part --dir /tmp/drop --eco $ECO", text)
        self.assertIn("--drop /tmp/drop", text)
        self.assertNotIn("evidence/", text, "no job names an evidence path: the drop's scan finds them")

    def test_script_order(self):
        for eco in ECOS:
            with self.subTest(eco=eco):
                lines = job_text(self.ci["acquire-" + eco])
                keys = [
                    first(lines, r"ledger\.py read"),
                    first(lines, r"bin/\$ACQUIRE_PY"),
                    first(lines, r"drop\.py part"),
                    first(lines, r"drop\.py empty"),
                    first(lines, r"drop\.py push"),
                    first(lines, r"drop\.py seal"),
                    first(lines, r"ledger\.py write"),
                ]
                self.assertNotIn(None, keys)
                self.assertEqual(keys, sorted(keys))
                self.assertEqual(len(set(keys)), len(keys))

    def test_rpm_job_timeout(self):
        # A whole-repo snapshot downloads many GB each run, so the rpm job gets 3 hours.
        self.assertEqual(self.ci["acquire-rpm"]["timeout"], "3h")
        for name, job in self.ci.items():
            if isinstance(job, dict) and name != "acquire-rpm":
                with self.subTest(job=name):
                    self.assertNotIn("timeout", job, "only acquire-rpm sets a timeout")

    def test_a_failed_acquire_stops_the_job_before_push_seal_and_write(self):
        # The acquire line has no `||` or `;` after it, so a bad package (exit 1) fails the job and
        # none of the later lines run: nothing is pushed, sealed or recorded.
        for eco in ECOS:
            with self.subTest(eco=eco):
                lines = job_text(self.ci["acquire-" + eco])
                run = [l for l in lines if "bin/$ACQUIRE_PY" in l]
                self.assertEqual(len(run), 1)
                self.assertNotRegex(run[0], r"\|\||;|\bset \+e\b")

    def test_acquire_gets_sent_and_pins_out(self):
        for eco in ECOS:
            with self.subTest(eco=eco):
                text = "\n".join(job_text(self.ci["acquire-" + eco]))
                self.assertIn("--sent sent.json", text)
                self.assertIn("--pins-out pins-$ECO.json", text)

    def test_raw_and_feed_pass_kind(self):
        for eco in ("raw", "feed"):
            text = "\n".join(job_text(self.ci["acquire-" + eco]))
            self.assertIn("--kind %s" % eco, text)
        self.assertEqual(self.ci["acquire-feed"]["variables"]["ACQUIRE_ONLY"], "$ACQUIRE_ONLY_FEED")
        self.assertEqual(self.ci["acquire-raw"]["variables"]["ACQUIRE_ONLY"], "$ACQUIRE_ONLY_RAW")
        for eco in ("raw", "feed"):
            self.assertEqual(self.ci["acquire-" + eco]["variables"]["ACQUIRE_PY"], "acquire_raw.py")

    def test_each_job_names_its_eco(self):
        for eco in ECOS:
            with self.subTest(eco=eco):
                job = self.ci["acquire-" + eco]
                self.assertEqual(job["variables"]["ECO"], eco)
                text = "\n".join(job_text(job))
                self.assertIn("--eco $ECO", text)

    def test_seal_and_write_only_after_empty_check(self):
        for eco in ECOS:
            with self.subTest(eco=eco):
                lines = job_text(self.ci["acquire-" + eco])
                empty = first(lines, r"drop\.py empty")
                for pat in (r"drop\.py push", r"drop\.py seal", r"ledger\.py write"):
                    for i, line in enumerate(lines):
                        if re.search(pat, line):
                            self.assertGreater(i, empty, line)

    def test_empty_exit_code_is_captured(self):
        # Only exit 0 means "nothing new"; exit 2 (a bad list) must fail the job.
        for eco in ECOS:
            with self.subTest(eco=eco):
                text = "\n".join(job_text(self.ci["acquire-" + eco]))
                self.assertIn("rc=0", text)
                self.assertIn("|| rc=$?", text)
                self.assertIn('if [ "$rc" = "0" ]; then exit 0; fi', text)
                self.assertIn('if [ "$rc" != "1" ]; then', text)

    def test_write_follows_seal_in_same_guarded_block(self):
        for eco in ECOS:
            with self.subTest(eco=eco):
                lines = job_text(self.ci["acquire-" + eco])
                seal = first(lines, r"drop\.py seal")
                write = first(lines, r"ledger\.py write")
                self.assertLess(seal, write)
                # Neither push, seal nor write may run outside the DROP_PUSH guard.
                self.assertLess(first(lines, r"drop\.py push"), seal)

    def test_drop_push_not_true_ignores_ledger_and_skips_upload(self):
        for eco in ECOS:
            with self.subTest(eco=eco):
                lines = job_text(self.ci["acquire-" + eco])
                # read gets --ignore, set only when DROP_PUSH is not "true"
                ign = first(lines, r'if \[ "\$DROP_PUSH" != "true" \]; then IGNORE="--ignore"')
                self.assertIsNotNone(ign)
                read = first(lines, r"ledger\.py read")
                self.assertLess(ign, read)
                self.assertIn("$IGNORE", lines[read])
                # push, seal and write sit inside the block that tests DROP_PUSH = true
                guard = first(lines, r'if \[ "\$DROP_PUSH" = "true" \]; then$')
                self.assertIsNotNone(guard)
                fi_line = first(lines[guard:], r"^fi$") + guard
                for pat in (r"drop\.py push", r"drop\.py seal", r"ledger\.py write"):
                    self.assertTrue(guard < first(lines, pat) < fi_line, pat)

    def test_ocp_keeps_pull_secret_handling(self):
        text = "\n".join(job_text(self.ci["acquire-ocp"]))
        for needle in (
            "unset RH_PULL_SECRET_B64",
            "export HOME=$(mktemp -d)",
            "ERROR BAD_ACQUIRE_OCP",
            "OK ocp skipped (ACQUIRE_OCP=false)",
            "ERROR NO_PULL_SECRET",
        ):
            self.assertIn(needle, text)
        self.assertNotIn("set -x", text)
        self.assertNotIn("REGISTRY_AUTH_FILE=", text)

    def test_ocp_skip_ends_without_drop_or_ledger(self):
        # With ACQUIRE_OCP=false the job must exit 0 before the ledger and drop steps.
        lines = job_text(self.ci["acquire-ocp"])
        skip = first(lines, r"OK ocp skipped")
        self.assertIsNotNone(skip)
        self.assertIn("exit 0", "\n".join(lines[skip:skip + 3]))
        self.assertLess(skip, first(lines, r"drop\.py part"))

    def test_drop_jobs_name_their_environment(self):
        for eco in ECOS:
            with self.subTest(eco=eco):
                self.assertEqual(
                    self.ci["acquire-" + eco].get("environment"),
                    {"name": "drop/" + eco, "action": "prepare"},
                )

    def test_only_drop_jobs_name_an_environment(self):
        named = sorted(k for k, v in self.ci.items() if isinstance(v, dict) and "environment" in v)
        self.assertEqual(named, sorted("acquire-" + eco for eco in ECOS))
        self.assertNotIn("environment", self.ci["unit-tests"])
        self.assertNotIn("environment", self.ci["fresh-container"])

    def test_every_environment_is_a_mapping(self):
        # The string form (`environment: drop/oci`) would slip past the exact-set checks.
        for name, job in self.ci.items():
            if isinstance(job, dict) and "environment" in job:
                with self.subTest(job=name):
                    self.assertIsInstance(job["environment"], dict)

    def test_no_job_traces_its_commands(self):
        # Under `set -x` or CI_DEBUG_TRACE the report line's $(printenv "$v") would
        # expand a secret into the job log.
        self.assertNotIn("CI_DEBUG_TRACE", json.dumps(self.ci))
        for name, job in self.ci.items():
            if not isinstance(job, dict):
                continue
            for line in job_text(job):
                with self.subTest(job=name, line=line):
                    self.assertIsNone(re.search(r"\bset\s+-\w*x|xtrace|\b(?:ba)?sh\s+-\w*x", line))

    def test_every_job_reports_its_secrets(self):
        for eco in ECOS:
            with self.subTest(eco=eco):
                self.assertEqual(job_text(self.ci["acquire-" + eco])[0], SECRET_REPORT)
        self.assertEqual(job_text(self.ci["unit-tests"])[0], SECRET_REPORT)
        # acquire-ocp must report before its ACQUIRE_OCP=false early exit.
        lines = job_text(self.ci["acquire-ocp"])
        self.assertLess(first(lines, r"SECRET_SCOPE"), first(lines, r"exit 0"))

    def test_report_line_never_prints_a_value(self):
        self.assertNotIn('echo "$RH', SECRET_REPORT)
        self.assertNotIn("$INTAKE_TOKEN", SECRET_REPORT)
        self.assertIn("printenv", SECRET_REPORT)

    def test_secrets_not_added_to_the_pipeline_file(self):
        text = open(ACQUIRE_CI, encoding="utf-8").read()
        self.assertNotIn("!reference", text)


class CatalogCiTest(unittest.TestCase):
    catalog_ci = CATALOG_CI

    def test_trigger_acquire(self):
        skip_unless_exists(self, self.catalog_ci,
                           "the catalog's CI is not next to this folder (the seeded acquire project)")
        ci = load(self.catalog_ci)
        job = ci["trigger-acquire"]
        self.assertEqual(job["trigger"], {"project": "supply-chain/acquire", "branch": "main"})
        self.assertEqual(job["needs"], ["validate-catalog"])
        self.assertEqual(len(job["rules"]), 1)
        cond = " ".join(job["rules"][0]["if"].split())
        self.assertEqual(
            cond, '$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH && $CI_PIPELINE_SOURCE == "push"')
        self.assertIn("validate-catalog", ci)


class SeededProjectGuardTest(unittest.TestCase):
    def test_catalog_test_skips_when_the_file_is_absent(self):
        class Absent(CatalogCiTest):
            catalog_ci = os.path.join(HERE, "no-such-folder", ".gitlab-ci.yml")
        result = unittest.TestResult()
        Absent("test_trigger_acquire").run(result)
        self.assertEqual((len(result.skipped), len(result.errors), len(result.failures)), (1, 0, 0))


class AcquireGroupVarsTest(unittest.TestCase):
    def test_secrets_unchanged_and_new_config_vars(self):
        path = os.path.join(HERE, "..", "..", "..", "inventory", "group_vars", "acquire.yml")
        skip_unless_exists(self, path, "lab/inventory is not next to the seed (the seeded acquire project)")
        gv = load(path)
        self.assertEqual(gv["acquire_job_secrets"], ["RH_PULL_SECRET_B64", "INTAKE_TOKEN"])
        for name in ("RESEND", "ACQUIRE_ONLY_FEED"):
            self.assertIn(name, gv["acquire_job_config_vars"])
        self.assertNotIn("variables", gv["acquire_schedule"])

    def test_secret_scopes_match_the_jobs(self):
        path = os.path.join(HERE, "..", "..", "..", "inventory", "group_vars", "acquire.yml")
        skip_unless_exists(self, path, "lab/inventory is not next to the seed (the seeded acquire project)")
        gv = load(path)
        scopes = gv["acquire_secret_scopes"]
        self.assertEqual(set(scopes), set(gv["acquire_job_secrets"]))
        ci = load(ACQUIRE_CI)
        envs = {
            name: job["environment"]["name"]
            for name, job in ci.items()
            if isinstance(job, dict) and isinstance(job.get("environment"), dict)
        }
        # GitLab's wildcard is * only, which fnmatch also handles.
        def jobs_seeing(secret):
            return sorted(n for n, e in envs.items() if fnmatch.fnmatchcase(e, scopes[secret]))
        self.assertEqual(jobs_seeing("INTAKE_TOKEN"), sorted("acquire-" + e for e in ECOS))
        self.assertEqual(jobs_seeing("RH_PULL_SECRET_B64"), ["acquire-ocp"])
        for secret, scope in scopes.items():
            self.assertNotEqual(scope, "*", secret + " must never be unscoped")


class VetCatalogCiTest(unittest.TestCase):
    """The vet catalog's validate job never runs DMZ-supplied code on an import branch (P1-F1-S5)."""

    def setUp(self):
        skip_unless_exists(self, VET_CATALOG_CI, "the vet catalog seed is not beside this folder")
        self.text = "\n".join(job_text(load(VET_CATALOG_CI)["validate-catalog"]))

    def arms(self):
        m = re.search(r"dmz/\*\)\n(.*?)\n\s*;;\n\s*\*\)\n(.*?)\n\s*;;\n\s*esac", self.text, re.S)
        self.assertIsNotNone(m, "the job needs a dmz/* arm and a default arm")
        return m.group(1), m.group(2)

    def test_dmz_arm_never_runs_the_branchs_tools(self):
        dmz, _ = self.arms()
        self.assertIn("git archive FETCH_HEAD catalog", dmz)
        self.assertIn("fetch", dmz)
        rest = dmz.replace('"$TRUSTED/catalog/tools', "").replace("-s catalog/tools/tests", "")
        self.assertNotIn("catalog/tools", rest)
        # the unit tests run from inside the trusted copy, so their relative path is main's
        self.assertRegex(dmz, r'\(cd "\$TRUSTED" && python -m unittest discover -s catalog/tools/tests\)')
        # only the entries are the branch's
        self.assertRegex(dmz, r'python "\$TRUSTED/catalog/tools/validate_catalog\.py" catalog/entries')

    def test_dmz_arm_fetch_trusts_the_lab_ca(self):
        # The job container trusts only its own CAs; the lab CA comes from the runner as a file.
        # Without it the fetch of main fails (vet catalog !23, pipeline 336, 2026-11-26).
        dmz, _ = self.arms()
        self.assertRegex(dmz, r'git -c http\.sslCAInfo="\$CI_SERVER_TLS_CA_FILE" fetch ')

    def test_branch_name_covers_merge_request_and_branch_pipelines(self):
        self.assertIn("CI_MERGE_REQUEST_SOURCE_BRANCH_NAME", self.text)
        self.assertIn("CI_COMMIT_BRANCH", self.text)

    def test_ordinary_arm_keeps_todays_behaviour(self):
        _, ordinary = self.arms()
        self.assertIn("python -m unittest discover -s catalog/tools/tests", ordinary)
        self.assertIn("python catalog/tools/validate_catalog.py catalog/entries", ordinary)
        self.assertNotIn("TRUSTED", ordinary)


class IntakeCatalogImportCiTest(unittest.TestCase):
    def test_a_refusal_is_a_warning_and_a_fault_is_a_failure(self):
        skip_unless_exists(self, INTAKE_CI, "the intake seed is not beside this folder")
        job = load(INTAKE_CI)["catalog-import"]
        # exit 2 is a refused drop; any other non-zero exit (a fault is 1) fails the job
        self.assertEqual(job["allow_failure"], {"exit_codes": [2]})
        self.assertNotIn("allow_failure", load(INTAKE_CI)["intake-drop"])


if __name__ == "__main__":
    unittest.main()
