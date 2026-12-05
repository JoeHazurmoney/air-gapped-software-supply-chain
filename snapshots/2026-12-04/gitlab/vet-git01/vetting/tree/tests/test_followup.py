"""Tests for bin/followup.py, the child pipeline the promote job writes (story P1-F5-S1, #142).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import os
import sys
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import followup  # noqa: E402

COMMIT = "a" * 40
WAITING = [{"record_path": "records/x.json", "record_sha256": "b" * 64, "sha256": "c" * 64, "kind": "file",
            "product_id": "tool", "reasons": []}]


def parse(text):
    return yaml.safe_load(text)


def jobs(doc):
    return {k: v for k, v in doc.items() if k not in ("stages", "variables")}


class RenderTests(unittest.TestCase):
    def test_only_auto(self):
        doc = parse(followup.render(True, [], "77", COMMIT))
        self.assertEqual(sorted(jobs(doc)), ["propose-manifests-auto"])
        job = doc["propose-manifests-auto"]
        self.assertEqual(job["trigger"], {"project": "supply-chain/manifests", "branch": "main"})
        self.assertEqual(job["variables"]["PROMOTED_COMMIT"], COMMIT)
        self.assertNotIn("needs", job)

    def test_waiting_only(self):
        doc = parse(followup.render(False, WAITING, "77"))
        self.assertEqual(sorted(jobs(doc)), ["approve-promotion", "propose-manifests-approved", "refuse-promotion"])
        for name, mode in (("approve-promotion", "approve"), ("refuse-promotion", "refuse")):
            job = doc[name]
            self.assertEqual(job["when"], "manual")
            self.assertIs(job["allow_failure"], True)
            self.assertEqual(job["tags"], ["promote-job"])
            self.assertEqual(job["image"], "$VET_TOOLS_IMAGE")
            self.assertEqual(job["resource_group"], "vetting")
            self.assertEqual(job["script"], ["python3 bin/promote.py " + mode])
        self.assertEqual(doc["approve-promotion"]["environment"]["name"], "promote/approved")
        self.assertEqual(doc["refuse-promotion"]["environment"]["name"], "promote/refused")
        # The manifests change is proposed only after a person approved, and takes the commit from that job.
        self.assertEqual(doc["propose-manifests-approved"]["needs"], ["approve-promotion"])
        self.assertEqual(doc["propose-manifests-approved"]["variables"]["PROMOTED_COMMIT"], "$PROMOTED_COMMIT")
        self.assertEqual(doc["approve-promotion"]["artifacts"]["reports"], {"dotenv": "promote.env"})

    def test_both(self):
        doc = parse(followup.render(True, WAITING, "77", COMMIT))
        self.assertEqual(sorted(jobs(doc)), ["approve-promotion", "propose-manifests-approved",
                                             "propose-manifests-auto", "refuse-promotion"])

    def test_nothing(self):
        text = followup.render(False, [], "77")
        doc = parse(text)
        self.assertEqual(sorted(jobs(doc)), ["nothing-to-do"])  # a pipeline with no jobs is refused by GitLab
        self.assertIn("script", doc["nothing-to-do"])

    def test_child_fetches_waiting_from_parent(self):
        doc = parse(followup.render(False, WAITING, "77"))
        for name in ("approve-promotion", "refuse-promotion"):
            needs = doc[name]["needs"]
            self.assertEqual(len(needs), 1)
            self.assertEqual(needs[0]["pipeline"], "$PARENT_PIPELINE_ID")
            self.assertEqual(needs[0]["job"], "promote-auto")
            self.assertIs(needs[0]["artifacts"], True)
        self.assertEqual(doc["variables"]["PARENT_PIPELINE_ID"], "77")

    def test_no_strategy_and_names_the_parent(self):
        text = followup.render(True, WAITING, "77", COMMIT)
        self.assertNotIn("strategy", text)
        self.assertEqual(parse(text)["variables"]["PROMOTED_FROM"], "$CI_PROJECT_URL/-/pipelines/77")

    def test_manifests_triggers_name_the_parent_pipeline_not_themselves(self):
        # A job variable that names itself ("$PROMOTED_FROM") is not expanded: the manifests project got
        # that text. Each trigger job spells out the pipeline URL.
        doc = parse(followup.render(True, WAITING, "77", COMMIT))
        for name in ("propose-manifests-auto", "propose-manifests-approved"):
            self.assertEqual(doc[name]["variables"]["PROMOTED_FROM"], "$CI_PROJECT_URL/-/pipelines/77", name)

    def test_manifests_triggers_may_fail_without_failing_the_pipeline(self):
        # supply-chain/manifests may have no pipeline a trigger can start yet (P1-F1-S8), and a
        # failed trigger must not turn a good promotion red.
        doc = parse(followup.render(True, WAITING, "77", COMMIT))
        for name in ("propose-manifests-auto", "propose-manifests-approved"):
            self.assertIs(doc[name]["allow_failure"], True, name)

    def test_bad_values_are_refused(self):
        for bad in ("", "7 7", "77\nevil: 1", "../1", None):
            with self.assertRaises(ValueError):
                followup.render(False, [], bad)
        with self.assertRaises(ValueError):
            followup.render(True, [], "77", "not-a-commit\nx: y")


if __name__ == "__main__":
    unittest.main()
