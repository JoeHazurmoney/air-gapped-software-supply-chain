"""Tests for the vetting project's .gitlab-ci.yml (story P1-F4-S1).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import ast
import os
import sys
import tempfile
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.join(os.path.dirname(HERE), "bin")
sys.path.insert(0, BIN)
import followup  # noqa: E402
with open(os.path.join(os.path.dirname(HERE), ".gitlab-ci.yml"), encoding="utf-8") as f:
    CI = yaml.safe_load(f)
CATALOG_CI = os.path.join(HERE, "..", "..", "catalog", ".gitlab-ci.yml")


def skip_unless_exists(testcase, path, why):
    """The seeded vetting project holds only this folder, so tests that read other seed
    folders must skip there rather than fail unit-tests. (Copied from dmz-acquire's tests:
    seeds don't import from each other.)"""
    if not os.path.exists(path):
        testcase.skipTest(why)


def protected_main_rule(cond):
    """What the workflow's second rule and vet-drops's rule must both say (P1-F4-S6)."""
    return " ".join(cond.split())


PROTECTED_MAIN = ('$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH && $CI_COMMIT_REF_PROTECTED == "true" && '
                  '($CI_PIPELINE_SOURCE == "schedule" || $CI_PIPELINE_SOURCE == "web" || '
                  '$CI_PIPELINE_SOURCE == "pipeline")')


class CiTests(unittest.TestCase):
    def test_vet_job_tags_only_vet_job(self):
        # The shared podman runner also has the tag `vetting`; the vet job must not be able to land there.
        self.assertEqual(CI["vet-drops"]["tags"], ["vet-job"])

    def test_vet_job_has_resource_group(self):
        self.assertEqual(CI["vet-drops"]["resource_group"], "vetting")

    def test_vet_job_only_protected_main_schedule_web_or_pipeline(self):
        rules = CI["vet-drops"]["rules"]
        self.assertEqual(len(rules), 1)
        cond = rules[0]["if"]
        self.assertIn("$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH", cond)
        self.assertIn('$CI_COMMIT_REF_PROTECTED == "true"', cond)
        for source in ("schedule", "web", "pipeline"):
            self.assertIn('$CI_PIPELINE_SOURCE == "%s"' % source, cond)
        self.assertNotIn("merge_request", cond)
        self.assertEqual(protected_main_rule(cond), PROTECTED_MAIN)

    def test_workflow_accepts_pipeline_on_protected_main_only(self):
        rules = CI["workflow"]["rules"]
        self.assertEqual(len(rules), 2)
        self.assertEqual(rules[0], {"if": '$CI_PIPELINE_SOURCE == "merge_request_event"'})
        cond = rules[1]["if"]
        self.assertIn("$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH", cond)
        self.assertIn('$CI_COMMIT_REF_PROTECTED == "true"', cond)
        for source in ("schedule", "web", "pipeline"):
            self.assertIn('$CI_PIPELINE_SOURCE == "%s"' % source, cond)
        self.assertNotIn("merge_request", cond)
        self.assertEqual(protected_main_rule(cond), PROTECTED_MAIN)

    def test_unit_tests_only_in_merge_requests(self):
        job = CI["unit-tests"]
        self.assertEqual(job["rules"], [{"if": '$CI_PIPELINE_SOURCE == "merge_request_event"'}])
        self.assertEqual(job["image"], "$VET_TOOLS_IMAGE")
        self.assertEqual(job["tags"], ["podman", "vetting"])

    def test_vet_job_runs_unit_tests_first(self):
        script = CI["vet-drops"]["script"]
        self.assertEqual(script, ["python3 -m unittest discover -s tests", "python3 bin/vet_drops.py"])

    def test_vet_job_keeps_the_reports_as_artifacts_even_on_failure(self):
        # The gzipped SBOMs and scans (P1-F4-S5). `when: always` keeps the drops done before a failure.
        self.assertEqual(CI["vet-drops"]["artifacts"],
                         {"paths": ["artifacts/reports/"], "expire_in": "30 days", "when": "always"})
        self.assertNotIn("artifacts", CI["unit-tests"])  # a merge request's job has nothing to keep

    def test_stages_and_variables(self):
        self.assertEqual(CI["stages"], ["test", "vet", "promote", "follow-up"])
        self.assertEqual(CI["variables"], {"VET_DRY_RUN": "false", "VET_AGAIN": "", "VET_FROM": "",
                                        "VET_CATALOG_WAIT_HOURS": "168", "VET_MEM_WAIT_S": "600",
                                        "PROMOTE_REJECTED_DAYS": "30"})
        self.assertEqual(CI["vet-drops"]["timeout"], "3h")


KEYWORDS = ("stages", "variables", "workflow", "default", "include")


def jobs():
    return {k: v for k, v in CI.items() if k not in KEYWORDS}


# The modules that write to the approved store, or build what it needs. The vetting job must not
# be able to reach them, even through another module (P.14: vetting cannot promote).
WRITERS = {"approved", "image_move", "promote", "promote_move", "promote_services", "promo_git",
           "promo_index", "followup", "ocp_promote", "purge"}


def imported_names(path):
    """The top-level module names a file imports, at any depth in the file."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module.split(".")[0]


def is_local(name, folder):
    return os.path.exists(os.path.join(folder, name + ".py")) or os.path.exists(os.path.join(folder, name, "__init__.py"))


def import_closure(start, folder):
    """Every module in `folder` that `start` imports, directly or not. Modules outside the folder
    (the standard library, jsonschema) are not followed."""
    seen, todo = set(), [start]
    while todo:
        name = todo.pop()
        if name in seen or not is_local(name, folder):
            continue
        seen.add(name)
        path = os.path.join(folder, name + ".py")
        if not os.path.exists(path):
            path = os.path.join(folder, name, "__init__.py")
        todo.extend(imported_names(path))
    return seen


class PromoteStageTests(unittest.TestCase):
    """The promote stage (P1-F5-S1, #142): its job, and the lines that keep vetting out of approved."""

    def test_stages_run_vet_then_promote_then_follow_up(self):
        self.assertEqual(CI["stages"][1:], ["vet", "promote", "follow-up"])
        self.assertEqual(CI["promote-auto"]["stage"], "promote")
        self.assertEqual(CI["follow-up"]["stage"], "follow-up")
        self.assertEqual(CI["vet-drops"]["stage"], "vet")

    def test_only_promote_jobs_have_an_environment(self):
        # GitLab hands the PROMOTION_* variables only to jobs of an environment named promote/*.
        # vet-drops has none, so it never gets them (#50 showed that scoping works on this GitLab).
        with_env = sorted(name for name, job in jobs().items() if "environment" in job)
        self.assertEqual(with_env, ["promote-auto"])
        self.assertNotIn("environment", CI["vet-drops"])
        self.assertEqual(CI["promote-auto"]["environment"], {"name": "promote/auto", "action": "prepare"})

    def test_promote_job_tags_only_promote_job(self):
        self.assertEqual(CI["promote-auto"]["tags"], ["promote-job"])
        users = sorted(name for name, job in jobs().items() if "promote-job" in (job.get("tags") or []))
        self.assertEqual(users, ["promote-auto"])
        # and the vet job must not be able to land on the promotion runner
        self.assertNotIn("promote-job", CI["vet-drops"]["tags"])

    def test_promote_job_shares_resource_group(self):
        # Two runs would fight for memory on vet-git01, and a promotion must not overlap a vetting run.
        self.assertEqual(CI["promote-auto"]["resource_group"], "vetting")
        self.assertEqual(CI["promote-auto"]["resource_group"], CI["vet-drops"]["resource_group"])

    def test_promote_rules_match_vet_rules(self):
        # Same sources, so a pipeline from the catalog merge ("pipeline", P1-F4-S6) promotes too.
        self.assertEqual(CI["promote-auto"]["rules"], CI["vet-drops"]["rules"])
        cond = CI["promote-auto"]["rules"][0]["if"]
        self.assertIn('$CI_PIPELINE_SOURCE == "pipeline"', cond)
        self.assertEqual(protected_main_rule(cond), PROTECTED_MAIN)

    def test_promote_and_follow_up_run_even_after_a_fault(self):
        # Rulings Q and R. A vet-drops fault must not stall promotion: promote reads only records that
        # are already pushed, and checks each one. A promote-auto fault must not hide the approve
        # buttons, or the trigger for what did promote. promote.py always writes its files first.
        # The `when` is the job's, not the rule's, so the rules still match vet-drops's.
        self.assertEqual(CI["promote-auto"]["when"], "always")
        self.assertEqual(CI["follow-up"]["when"], "always")
        self.assertEqual(CI["promote-auto"]["rules"], CI["vet-drops"]["rules"])
        self.assertEqual(CI["follow-up"]["rules"], CI["vet-drops"]["rules"])
        for rule in CI["promote-auto"]["rules"] + CI["follow-up"]["rules"]:
            self.assertNotIn("when", rule)  # a rule's own `when` would override the job's
        self.assertNotIn("when", CI["vet-drops"])  # vet-drops is unchanged
        self.assertEqual(CI["promote-auto"]["artifacts"]["when"], "always")

    def test_promote_job_runs_the_tools_image_and_keeps_its_files(self):
        job = CI["promote-auto"]
        self.assertEqual(job["image"], "$VET_TOOLS_IMAGE")
        self.assertEqual(job["script"], ["python3 bin/promote.py auto"])
        self.assertEqual(job["artifacts"]["paths"], ["waiting.json", "follow-up.yml", "promote-report.json"])
        self.assertEqual(job["artifacts"]["expire_in"], "30 days")
        # a fault still leaves the report; promote.env carries PROMOTED_COMMIT to the child's trigger jobs
        self.assertEqual(job["artifacts"]["when"], "always")
        self.assertEqual(job["artifacts"]["reports"], {"dotenv": "promote.env"})
        # the vet job's SBOMs and scans are big, and this job has no use for them
        self.assertEqual(job["dependencies"], [])

    def test_the_purge_window_is_a_plain_variable_with_a_default(self):
        # P1-F5-S3 (#239). A plain variable, so a person can lower it for one run. The job reads the same name.
        self.assertEqual(CI["variables"]["PROMOTE_REJECTED_DAYS"], "30")
        with open(os.path.join(os.path.dirname(HERE), "bin", "purge.py"), encoding="utf-8") as f:
            self.assertIn("PROMOTE_REJECTED_DAYS", f.read())

    def test_promote_jobs_timeout_2h(self):
        # C13. An OpenShift set moves in the approve job, and a set can take over an hour. A job
        # with no timeout gets the project's default of one hour and dies half way through a move.
        # The refuse job gets the same, so the two buttons are alike.
        self.assertEqual(CI["promote-auto"]["timeout"], "2h")
        doc = yaml.safe_load(followup.render(True, [{"record_path": "x"}], "77", "a" * 40))
        for name in ("approve-promotion", "refuse-promotion"):
            self.assertEqual(doc[name]["timeout"], "2h", name)

    def test_follow_up_does_not_wait_on_the_child(self):
        job = CI["follow-up"]
        self.assertEqual(job["trigger"], {"include": [{"artifact": "follow-up.yml", "job": "promote-auto"}]})
        # P1-F4-S6's catalog pipeline waits on this pipeline (strategy: depend), so this one must
        # not wait for a person to click.
        self.assertNotIn("strategy", job["trigger"])
        self.assertNotIn("strategy", job)
        self.assertEqual(job["variables"], {"PARENT_PIPELINE_ID": "$CI_PIPELINE_ID"})
        self.assertEqual(job["rules"], CI["vet-drops"]["rules"])

    def test_the_childs_manual_jobs_do_not_hold_the_pipeline(self):
        doc = yaml.safe_load(followup.render(True, [{"record_path": "x"}], "77", "a" * 40))
        manual = [n for n, j in doc.items() if isinstance(j, dict) and j.get("when") == "manual"]
        self.assertEqual(sorted(manual), ["approve-promotion", "refuse-promotion"])
        for name in manual:
            self.assertIs(doc[name]["allow_failure"], True, name)
        self.assertEqual(doc["approve-promotion"]["environment"]["name"], "promote/approved")
        self.assertEqual(doc["refuse-promotion"]["environment"]["name"], "promote/refused")

    def test_no_promotion_secret_is_named_in_the_file(self):
        # Task 8 sets these as GitLab variables scoped to promote/*. A value here would defeat that.
        with open(os.path.join(os.path.dirname(HERE), ".gitlab-ci.yml"), encoding="utf-8") as f:
            text = f.read()
        for name in ("PROMOTION_USER", "PROMOTION_PASSWORD", "PROMOTIONS_TOKEN", "PROMOTION_APPROVERS"):
            self.assertNotIn(name, text)
        self.assertNotIn("variables", CI["promote-auto"])

    def test_the_vetting_job_is_unchanged(self):
        job = CI["vet-drops"]
        self.assertEqual(job["script"], ["python3 -m unittest discover -s tests", "python3 bin/vet_drops.py"])
        self.assertEqual(job["tags"], ["vet-job"])
        self.assertEqual(job["timeout"], "3h")


class ImportClosureTests(unittest.TestCase):
    def test_vet_drops_never_imports_writers(self):
        # The vetting job's identity can read quarantine only. If its code could import the module
        # that writes to approved, a fooled scanner could be made to call it.
        closure = import_closure("vet_drops", BIN)
        self.assertIn("vet_drops", closure)
        self.assertIn("records", closure)  # the scan really reached the modules it uses
        self.assertEqual(sorted(closure & WRITERS), [])

    def test_the_scan_finds_a_writer_behind_another_module(self):
        with tempfile.TemporaryDirectory() as d:
            for name, body in (("top", "import middle\n"), ("middle", "def f():\n    from promote_move import x\n"),
                               ("promote_move", "import approved\n"), ("approved", "")):
                with open(os.path.join(d, name + ".py"), "w", encoding="utf-8") as f:
                    f.write(body)
            self.assertEqual(sorted(import_closure("top", d) & WRITERS), ["approved", "promote_move"])


class CatalogTriggerTest(unittest.TestCase):
    """The vet catalog's CI starts vetting on a merge to main (P1-F4-S6). Its file sits in
    lab/seed/catalog, which the seeded vetting project doesn't have, so these skip there."""
    catalog_ci = CATALOG_CI

    def setUp(self):
        skip_unless_exists(self, self.catalog_ci, "the vet catalog seed is not beside this folder")
        with open(self.catalog_ci, encoding="utf-8") as f:
            self.ci = yaml.safe_load(f)
        self.job = self.ci.get("trigger-vetting", {})

    def test_trigger_vetting_only_on_main_push(self):
        # An import MR's pipeline runs on its dmz/* branch, so this rule must never match it.
        self.assertEqual(self.job.get("needs"), ["validate-catalog"])
        self.assertEqual(len(self.job.get("rules", [])), 1)
        cond = " ".join(self.job["rules"][0]["if"].split())
        self.assertEqual(cond, '$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH && $CI_PIPELINE_SOURCE == "push"')

    def test_trigger_vetting_targets_vetting_main_and_waits(self):
        trigger = self.job.get("trigger", {})
        self.assertEqual(trigger.get("project"), "supply-chain/vetting")
        self.assertEqual(trigger.get("branch"), "main")
        self.assertEqual(trigger.get("strategy"), "depend")

    def test_trigger_vetting_forwards_nothing(self):
        # A forwarded VET_* variable would change what vetting does.
        self.assertEqual(self.job.get("trigger", {}).get("forward"),
                         {"yaml_variables": False, "pipeline_variables": False})
        self.assertIn("trigger", self.job)
        self.assertNotIn("variables", self.job)

    def test_catalog_has_no_workflow_or_mr_pipelines(self):
        self.assertNotIn("workflow", self.ci)
        self.assertIn("validate-catalog", self.ci)
        for name, job in self.ci.items():
            for rule in job.get("rules", []):
                self.assertNotIn("merge_request_event", rule.get("if", ""), name)


class CatalogGuardTest(unittest.TestCase):
    def test_catalog_tests_skip_when_absent(self):
        class Absent(CatalogTriggerTest):
            catalog_ci = os.path.join(HERE, "no-such-folder", ".gitlab-ci.yml")
        result = unittest.TestResult()
        Absent("test_trigger_vetting_only_on_main_push").run(result)
        self.assertEqual((len(result.skipped), len(result.errors), len(result.failures)), (1, 0, 0))


if __name__ == "__main__":
    unittest.main()
