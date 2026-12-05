"""Tests for the CI files and lab settings of the manifest bot (story P1-F1-S8, Task 12).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

These read YAML and text only. They run no pipeline. They keep the rules that matter from
drifting: where each job runs, which secrets it can see, and that the bridge never starts the bot
for a value that is not a commit. The tests run from a lab copy in the job image (run-tests.sh).
"""
import os
import re
import shlex
import sys
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
SEED = os.path.dirname(HERE)
LAB = os.path.dirname(os.path.dirname(SEED))
sys.path.insert(0, os.path.join(SEED, "bin"))
import propose_locks  # noqa: E402

# The release project is seeded with this folder alone. There the lab's files are not beside it,
# so these tests skip. They run in a lab copy, as run-tests.sh does.
IN_LAB = os.path.isdir(os.path.join(LAB, "inventory")) and os.path.isdir(os.path.join(LAB, "playbooks"))
SECRETS = ("MANIFEST_BOT_TOKEN", "NEXUS_PASSWORD", "LAB_CA", "BUNDLES_TOKEN")  # LAB_CA: no longer a variable here
HEX40 = "/^[0-9a-f]{40}$/"
COMMIT = "9086f8c4d1e2a3b4c5d6e7f8091a2b3c4d5e6f70"


def _text(*parts):
    with open(os.path.join(LAB, *parts), encoding="utf-8") as fh:
        return fh.read()


def _yaml(*parts):
    return yaml.safe_load(_text(*parts))


def _rules(job):
    return [r.get("if", "") for r in job.get("rules", [])]


def _ci_vars():
    """The project variables release_job.yml sets: {key: item}."""
    play = _yaml("playbooks", "release_job.yml")[0]
    return {item["key"]: item for item in play["vars"]["__ci_vars"]}


def _script(job):
    return "\n".join(str(s) for s in job.get("script", []))


def _walk(items):
    """Every task of a play, with the tasks inside blocks."""
    for task in items:
        yield task
        yield from _walk(task.get("block") or [])


def _record_token_tasks():
    """The tasks of release_job.yml that make a token with tasks/gitlab_bot_token.yml."""
    return [t for t in _walk(_yaml("playbooks", "release_job.yml")[0]["tasks"])
            if "gitlab_bot_token.yml" in str(t.get("ansible.builtin.include_tasks", ""))]


def _env_line(line):
    """A script line `env -u A -u B cmd args`: (the names it drops, the command it runs)."""
    words = shlex.split(line)
    assert words[0] == "env", line
    dropped, i = set(), 1
    while i < len(words) and words[i] == "-u":
        dropped.add(words[i + 1])
        i += 2
    return dropped, words[i:]


RELEASE_SECRETS = tuple(propose_locks.SECRETS) + ("RELEASE_BOT_TOKEN",)


@unittest.skipUnless(IN_LAB, "needs the lab files beside the seed")
class _Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.release = _yaml("seed", "release", ".gitlab-ci.yml")
        cls.manifests = _yaml("seed", "manifests", ".gitlab-ci.yml")


class ReleasePipelineTests(_Files):
    def test_propose_locks_only_on_main_with_release_tag(self):
        job = self.release["propose-locks"]
        self.assertEqual(job["tags"], ["release"])
        self.assertEqual(len(job["rules"]), 1)
        rule = job["rules"][0]["if"]
        self.assertIn("$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH", rule)
        self.assertIn('$CI_COMMIT_REF_PROTECTED == "true"', rule)
        for source in ("pipeline", "schedule", "web"):
            self.assertIn('$CI_PIPELINE_SOURCE == "%s"' % source, rule)
        self.assertNotIn("merge_request_event", rule)
        self.assertEqual(job["image"], "$RELEASE_TOOLS_IMAGE")
        self.assertEqual(job["timeout"], "30m")
        # The workflow lets main run for the same three sources, and MRs run unit-tests.
        workflow = [r["if"] for r in self.release["workflow"]["rules"]]
        self.assertEqual(len(workflow), 2)
        self.assertIn("merge_request_event", workflow[0])
        # The job's rule is the workflow rule plus one guard: a build trigger must not run the bot.
        words = rule.split()
        self.assertEqual(words[-4:], ["&&", "$BUNDLE_TARGET", "==", "null"])
        self.assertEqual(words[:-4], workflow[1].split())

    def test_unit_tests_have_no_secrets(self):
        job = self.release["unit-tests"]
        self.assertEqual(job["tags"], ["podman"])
        self.assertEqual(_rules(job), ['$CI_PIPELINE_SOURCE == "merge_request_event"'])
        self.assertNotIn("variables", job)
        text = yaml.safe_dump(job)
        for name in SECRETS + ("CI_JOB_TOKEN",):
            self.assertNotIn(name, text)
        self.assertIn("unittest discover", _script(job))

    def test_the_bots_tests_run_without_the_secrets(self):
        """M4: the secrets are in the job's environment, so the unit tests step must not see them."""
        script = self.release["propose-locks"]["script"]
        tests = [i for i, line in enumerate(script) if "unittest discover" in line]
        bot = [i for i, line in enumerate(script) if "bin/propose_locks.py" in line]
        self.assertEqual((len(tests), len(bot)), (1, 1))
        self.assertLess(tests[0], bot[0], "the tests run first")
        words = shlex.split(script[tests[0]])
        self.assertEqual(words[0], "env", "the test step must start with env, to drop the secrets")
        dropped = set()
        for flag, name in zip(words[1:], words[2:]):
            if flag == "-u":
                dropped.add(name)
        self.assertEqual(dropped, set(RELEASE_SECRETS))
        # env runs the words after its options, so the tests still start with python3 -m unittest.
        start = words.index("python3")
        self.assertEqual(words[start:start + 3], ["python3", "-m", "unittest"])
        self.assertEqual(len(words[1:start]), 2 * len(dropped), "env gets -u NAME pairs and nothing else")
        # The bot's own line keeps the secrets it needs, and drops the build job's token, which it never uses.
        dropped, command = _env_line(script[bot[0]])
        self.assertEqual(dropped, {"RELEASE_BOT_TOKEN"})
        self.assertEqual(command, ["python3", "bin/propose_locks.py"])
        self.assertTrue(not dropped & set(propose_locks.SECRETS))

    def test_resource_group_set(self):
        self.assertEqual(self.release["propose-locks"]["resource_group"], "propose-locks")

    def test_job_env_contract(self):
        """Every variable the bot needs reaches the job, and the job overrides none of GitLab's own."""
        job = self.release["propose-locks"]
        set_here = set(self.release.get("variables") or {}) | set(job.get("variables") or {})
        for name in set_here:
            self.assertFalse(name.startswith("CI_"), "the job must not set %s: GitLab does" % name)
        self.assertIn("bin/propose_locks.py", _script(job))
        self.assertIn("unittest discover", _script(job))
        # GitLab gives CI_* variables to every job. The project's variables are the bot's two secrets and
        # the build job's token: the build job's token is a second secret. Its settings are in bot.json on
        # main, with the endpoints and project paths (Ruling AK).
        project_vars = set(_ci_vars())
        self.assertEqual(sorted(propose_locks.SECRETS), ["MANIFEST_BOT_TOKEN", "NEXUS_PASSWORD"])
        self.assertEqual(sorted(project_vars), sorted(RELEASE_SECRETS))
        for name in ("LAB_CA", "NEXUS_URL", "NEXUS_USER", "REGISTRY_HOST", "MANIFESTS_PROJECT", "CATALOG_PROJECT",
                     "PROMOTIONS_PROJECT", "BUNDLES_PROJECT", "BUNDLE_MIN_FREE_MB", "BUNDLES_ROOT"):
            self.assertNotIn(name, project_vars, "%s is read from bot.json now" % name)
        # The pipeline source gives the job these two as trigger variables, never as project variables.
        for name in ("MANIFEST_BOT_TARGET", "PROMOTION_PIPELINE_URL"):
            self.assertNotIn(name, project_vars)

    def test_stages(self):
        self.assertEqual(self.release["stages"], ["test", "propose", "bundle"])

    def test_build_bundle_only_on_main_with_target(self):
        job = self.release["build-bundle"]
        self.assertEqual(job["stage"], "bundle")
        self.assertEqual(job["tags"], ["bundle"])
        self.assertEqual(job["image"], "$RELEASE_TOOLS_IMAGE")
        self.assertEqual(job["resource_group"], "build-bundle")
        self.assertEqual(job["timeout"], "90m")
        self.assertEqual(len(job["rules"]), 1)
        rule = job["rules"][0]["if"]
        self.assertIn("$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH", rule)
        self.assertIn('$CI_COMMIT_REF_PROTECTED == "true"', rule)
        for source in ("pipeline", "web"):
            self.assertIn('$CI_PIPELINE_SOURCE == "%s"' % source, rule)
        self.assertNotIn("schedule", rule)
        self.assertNotIn("merge_request_event", rule)
        self.assertIn("$BUNDLE_TARGET != null", rule)
        # The workflow lets a build trigger in: it arrives with source "pipeline" on protected main.
        workflow = [r["if"] for r in self.release["workflow"]["rules"]]
        self.assertIn('$CI_PIPELINE_SOURCE == "pipeline"', workflow[1])
        # The bot and the build never run for the same pipeline.
        self.assertTrue(_rules(self.release["propose-locks"])[0].endswith("$BUNDLE_TARGET == null"))

    def test_build_bundle_tests_run_without_the_secrets(self):
        """The tests run first, under env -u for the three secrets. The build's own line keeps them."""
        script = self.release["build-bundle"]["script"]
        tests = [i for i, line in enumerate(script) if "unittest discover" in line]
        build = [i for i, line in enumerate(script) if "bin/build_bundle.py" in line]
        self.assertEqual((len(tests), len(build)), (1, 1))
        self.assertLess(tests[0], build[0], "the tests run first")
        words = shlex.split(script[tests[0]])
        self.assertEqual(words[0], "env")
        dropped = {name for flag, name in zip(words[1:], words[2:]) if flag == "-u"}
        self.assertEqual(dropped, {"MANIFEST_BOT_TOKEN", "NEXUS_PASSWORD", "RELEASE_BOT_TOKEN"})
        start = words.index("python3")
        self.assertEqual(words[start:start + 3], ["python3", "-m", "unittest"])
        self.assertEqual(len(words[1:start]), 2 * len(dropped), "env gets -u NAME pairs and nothing else")
        # The build's own line keeps the three it uses, and drops the bot's token, which it never uses.
        dropped, command = _env_line(script[build[0]])
        self.assertEqual(dropped, {"MANIFEST_BOT_TOKEN"})
        self.assertEqual(command, ["python3", "bin/build_bundle.py"])

    def test_build_bundle_sets_no_variable_the_job_reads(self):
        """A pipeline variable outranks a project variable, so the file sets none. It does not set the git
        user either: build_bundle.py gives git `gitlab-ci-token` itself, and git's environment is a short list."""
        job = self.release["build-bundle"]
        self.assertNotIn("variables", job)
        self.assertNotIn("variables", self.release)
        self.assertNotIn("MANIFEST_BOT_GIT_USER", yaml.safe_dump(self.release))

    # ---- write-media (P1-F6-S3) ----

    def test_write_media_manual_on_main_only(self):
        job = self.release["write-media"]
        self.assertEqual(job["stage"], "bundle")
        self.assertEqual(job["tags"], ["media-write"])
        self.assertEqual(job["image"], "$RELEASE_TOOLS_IMAGE")
        self.assertEqual(job["resource_group"], "write-media")
        self.assertEqual(job["timeout"], "30m")
        self.assertEqual(len(job["rules"]), 1)
        rule = job["rules"][0]
        self.assertEqual(rule["when"], "manual")
        self.assertIs(rule["allow_failure"], True)
        self.assertIn("$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH", rule["if"])
        self.assertIn('$CI_COMMIT_REF_PROTECTED == "true"', rule["if"])
        for source in ("pipeline", "schedule", "web"):
            self.assertIn('$CI_PIPELINE_SOURCE == "%s"' % source, rule["if"])
        self.assertNotIn("merge_request_event", rule["if"])
        # The stage list is unchanged: the job shares the build's stage.
        self.assertIn("bundle", self.release["stages"])

    def test_write_media_drops_the_other_secrets(self):
        """The tests run first and see no secret. The program's line drops the three older ones and keeps its own."""
        script = self.release["write-media"]["script"]
        tests = [i for i, line in enumerate(script) if "unittest discover" in line]
        program = [i for i, line in enumerate(script) if "bin/write_media.py" in line]
        self.assertEqual((len(tests), len(program), len(script)), (1, 1, 2))
        self.assertLess(tests[0], program[0], "the tests run first")
        dropped, command = _env_line(script[tests[0]])
        self.assertEqual(dropped, {"MANIFEST_BOT_TOKEN", "NEXUS_PASSWORD", "RELEASE_BOT_TOKEN", "MEDIA_BOT_TOKEN"})
        self.assertEqual(command, ["python3", "-m", "unittest", "discover", "-s", "tests"])
        dropped, command = _env_line(script[program[0]])
        self.assertEqual(dropped, {"MANIFEST_BOT_TOKEN", "NEXUS_PASSWORD", "RELEASE_BOT_TOKEN"})
        self.assertNotIn("MEDIA_BOT_TOKEN", dropped)
        self.assertEqual(command, ["python3", "bin/write_media.py"])

    def test_write_media_sets_only_BUNDLE(self):
        """A pipeline variable outranks a project variable, so the job sets only the name the person fills in."""
        self.assertEqual(self.release["write-media"]["variables"], {"BUNDLE": ""})
        self.assertNotIn("variables", self.release)
        for name, job in self.release.items():
            if name != "write-media" and isinstance(job, dict):
                self.assertNotIn("variables", job, name)

    def test_write_media_is_scoped_to_its_environment(self):
        """Only a job that names environment media/write gets MEDIA_BOT_TOKEN, which is scoped to media/*."""
        env = self.release["write-media"]["environment"]
        self.assertEqual(env, {"name": "media/write", "action": "prepare"})
        others = [name for name, job in self.release.items()
                  if name != "write-media" and isinstance(job, dict) and "environment" in job]
        self.assertEqual(others, [])
        self.assertNotIn("environment", self.release)  # no default for every job

    def test_media_mount_constant_matches_inventory(self):
        import write_media
        self.assertEqual(write_media.MEDIA_MOUNT, _yaml("inventory", "group_vars", "transfer_media.yml")["transfer_media_mount"])


class BotConfigSeedTests(_Files):
    """Ruling AK: the seed renders bot.json and the CA file from the inventory, like vetting's promotion.json."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        seeds = _yaml("inventory", "host_vars", "vet-git01.yml")["gitlab_seeds"]
        cls.seed = next(s for s in seeds if s["project"] == "release")
        cls.rendered = {r["path"]: r["content"] for r in cls.seed["rendered"]}

    def test_the_seed_renders_the_config_and_the_ca(self):
        self.assertEqual(sorted(self.rendered), ["bot.json", "lab-ca.crt"])

    def test_every_key_the_bot_reads_is_rendered_from_the_inventory(self):
        text = self.rendered["bot.json"]
        for key in propose_locks.CONFIG_KEYS + propose_locks.PROJECT_KEYS:
            self.assertIn("'%s'" % key, text, key)
        for var in ("gitlab_external_url", "intake_nexus_url", "release_nexus_user", "release_registry_host",
                    "gitlab_group", "promotion_project"):
            self.assertIn(var, text, var)
        self.assertIn("to_nice_json", text)
        self.assertIn("'ca_file': 'lab-ca.crt'", text)

    def test_bundle_block_rendered_in_bot_json(self):
        text = self.rendered["bot.json"]
        self.assertIn("'bundle': {'root': bundle_mount_dir, 'min_free_mb': bundle_min_free_mb}", text)
        servers = _yaml("inventory", "group_vars", "gitlab_servers.yml")
        self.assertEqual(servers["bundle_mount_dir"], "/bundles")
        # The cap of the bundle runner (1,536 MB) plus 300 (Ruling S4-D5).
        self.assertEqual(servers["bundle_min_free_mb"], 1836)
        self.assertEqual(servers["bundle_min_free_mb"], servers["bundle_runner_memory_mb"] + 300)
        self.assertIn("bundle", propose_locks.CONFIG_KEYS)

    def test_the_ca_comes_from_the_lab_secrets_folder(self):
        self.assertIn("lab_secrets_dir", self.rendered["lab-ca.crt"])
        self.assertIn("lab-ca.crt", self.rendered["lab-ca.crt"])

    def test_the_bot_names_the_file_the_seed_renders(self):
        self.assertEqual(os.path.basename(propose_locks.CONFIG_FILE), "bot.json")
        self.assertIn("bot.json", self.rendered)

    def test_the_rendered_files_are_not_in_the_seed_folder(self):
        # They are made from the inventory. A copy in the folder would be a second, stale source.
        for name in self.rendered:
            self.assertFalse(os.path.exists(os.path.join(SEED, name)), name)


class ManifestsPipelineTests(_Files):
    def test_check_lock_uses_job_token_only(self):
        job = self.manifests["check-lock"]
        self.assertEqual(job["image"], "$RELEASE_TOOLS_IMAGE")
        self.assertEqual(job["tags"], ["podman"])
        text = yaml.safe_dump(job) + yaml.safe_dump(self.manifests.get("variables") or {})
        for name in SECRETS:
            self.assertNotIn(name, text)
        script = _script(job)
        self.assertIn("CI_JOB_TOKEN", script)
        self.assertIn("CI_SERVER_TLS_CA_FILE", script)
        rules = job["rules"]
        modes = {r["if"]: r.get("variables", {}).get("LOCK_MODE") for r in rules}
        mr = [m for cond, m in modes.items() if "merge_request_event" in cond]
        main = [m for cond, m in modes.items() if "$CI_DEFAULT_BRANCH" in cond]
        self.assertEqual((mr, main), (["mr"], ["build"]))
        # Main is checked in build mode: a lock that is only as fresh as the last bot run
        # must not turn main red whenever new content is approved.
        # It clones the four projects, with the branch each one's data lives on.
        for project in ("RELEASE_PROJECT", "CATALOG_PROJECT", "PROMOTIONS_PROJECT", "BUNDLES_PROJECT"):
            self.assertIn(project, script)
        self.assertRegex(script, r"BUNDLES_PROJECT\"?\}?\s+vetting")
        self.assertRegex(script, r"PROMOTIONS_PROJECT\"?\}?\s+main")

    def test_check_lock_gets_every_argument(self):
        script = _script(self.manifests["check-lock"])
        for flag in ("--catalog", "--index", "--records", "--main-lock-dir", "--mode"):
            self.assertIn(flag, script)
        self.assertIn("catalog/entries", script)   # where the catalog project keeps its entries
        self.assertIn("lockfiles", script)         # main's lock files
        # Without --main-lock-dir, check_lock refuses mr mode. So it is passed only with mr.
        self.assertRegex(script, r'(?s)"\$LOCK_MODE" = mr.*--main-lock-dir')

    def test_relock_only_on_bot_branches(self):
        job = self.manifests["relock"]
        self.assertEqual(len(job["rules"]), 1)
        rule = job["rules"][0]
        self.assertEqual(rule["when"], "manual")
        # A manual job set in rules defaults to allow_failure false, which blocks the pipeline,
        # and manifests merges only on a passing pipeline. MR !15 was held this way (pipeline 1093).
        self.assertIs(rule.get("allow_failure"), True)
        self.assertIn("merge_request_event", rule["if"])
        self.assertIn("$CI_MERGE_REQUEST_SOURCE_BRANCH_NAME =~ /^manifest-bot\\/", rule["if"])
        self.assertEqual(job["trigger"], {"project": "supply-chain/release", "branch": "main"})
        # The target is cut from the branch name by a job that runs first, on the same branches.
        self.assertEqual(job["variables"], {"MANIFEST_BOT_TARGET": "$RELOCK_TARGET"})
        self.assertIn("relock-target", [n if isinstance(n, str) else n["job"] for n in job["needs"]])
        cut = self.manifests["relock-target"]
        self.assertEqual(cut["rules"][0]["if"], rule["if"])
        self.assertIn("manifest-bot/", _script(cut))
        self.assertEqual(cut["artifacts"]["reports"]["dotenv"], "relock.env")

    def test_build_trigger_manual_on_main_only(self):
        self.assertEqual(self.manifests["stages"], ["test", "relock", "propose", "bundle"])
        job = self.manifests["build-bundle:target-a"]
        self.assertEqual(job["stage"], "bundle")
        self.assertEqual(len(job["rules"]), 1)
        rule = job["rules"][0]
        self.assertEqual(rule["if"], '$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH && $CI_PIPELINE_SOURCE != "pipeline"')
        self.assertEqual(rule["when"], "manual")
        # Without allow_failure a manual job set in rules blocks the pipeline (the relock lesson, MR !15).
        self.assertIs(rule.get("allow_failure"), True)
        self.assertEqual(job["trigger"], {"project": "supply-chain/release", "branch": "main"})
        self.assertEqual(job["variables"], {"BUNDLE_TARGET": "target-a", "LOCK_COMMIT": "$CI_COMMIT_SHA"})
        self.assertNotIn("script", job)
        # One block for each target, added by hand. Each names a manifest in the seed.
        for name in [n for n in self.manifests if n.startswith("build-bundle:")]:
            target = name.split(":", 1)[1]
            self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(SEED), "manifests", target + ".yaml")), name)
            self.assertEqual(self.manifests[name]["variables"]["BUNDLE_TARGET"], target)

    def test_bridge_runs_only_for_upstream_pipeline(self):
        job = self.manifests["propose-locks"]
        self.assertEqual(len(job["rules"]), 1)
        rule = job["rules"][0]["if"]
        self.assertIn('$CI_PIPELINE_SOURCE == "pipeline"', rule)
        self.assertIn("$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH", rule)
        self.assertEqual(job["trigger"], {"project": "supply-chain/release", "branch": "main"})
        self.assertEqual(job["variables"], {"PROMOTION_PIPELINE_URL": "$PROMOTED_FROM"})
        self.assertNotIn("script", job)   # a trigger job has none
        # No other job of the project runs for a pipeline started by another pipeline.
        for name, other in self.manifests.items():
            if isinstance(other, dict) and "rules" in other and name not in ("propose-locks", "propose-locks-skipped", "workflow"):
                for cond in _rules(other):
                    self.assertNotRegex(cond, r'CI_PIPELINE_SOURCE\s*==\s*"pipeline"', name)
                    if "$CI_DEFAULT_BRANCH" in cond:
                        self.assertIn('$CI_PIPELINE_SOURCE != "pipeline"', cond, name)

    def test_bridge_refuses_non_40_hex(self):
        bridge = self.manifests["propose-locks"]["rules"][0]["if"]
        skipped = self.manifests["propose-locks-skipped"]["rules"][0]["if"]
        self.assertIn("$PROMOTED_COMMIT =~ " + HEX40, bridge)
        self.assertIn("$PROMOTED_COMMIT !~ " + HEX40, skipped)
        self.assertIn('$CI_PIPELINE_SOURCE == "pipeline"', skipped)
        pattern = re.compile(HEX40[1:-1])
        self.assertTrue(pattern.search(COMMIT))
        # The literal text G4's approve job sends when it promoted nothing (manifests pipeline 866).
        for bad in ("$PROMOTED_COMMIT", "", COMMIT.upper(), COMMIT[:39], COMMIT + "0", "main", COMMIT + "\n; x"):
            self.assertIsNone(pattern.fullmatch(bad), repr(bad))
        # The skipped job is a visible no-op that says why.
        job = self.manifests["propose-locks-skipped"]
        self.assertIn("PROMOTED_COMMIT", _script(job))
        self.assertNotIn("trigger", job)


@unittest.skipUnless(IN_LAB, "needs the lab files beside the seed")
class LabSettingsTests(unittest.TestCase):
    def test_release_image_has_no_jsonschema(self):
        text = _text("images", "release-tools", "Containerfile")
        # The name stays from P1-F1-S8. The bundle manifest is schema-checked, so the image gains
        # jsonschema (P1-F6-S2), for bundle_manifest.py only. The bot's own modules must not need it.
        commands = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
        # rpm-build stays out of the job image: the fixtures' RPMs come from a throwaway container.
        self.assertNotIn("rpm-build", commands)
        install = re.search(r"dnf -y install.*?&& dnf clean all", commands, re.S).group(0)
        for package in ("python3", "python3-pyyaml", "git-core", "skopeo", "createrepo_c",
                        "dnf-plugins-core", "zstd", "python3-jsonschema"):
            self.assertRegex(install, r"(?<![\w-])%s(?![\w-])" % re.escape(package))
        # The same base, by the same digest, as vet-tools.
        base = lambda t: re.search(r"^FROM (\S+)$", t, re.M).group(1)  # noqa: E731
        self.assertEqual(base(text), base(_text("images", "vet-tools", "Containerfile")))
        self.assertIn("@sha256:", base(text))
        # Only bundle_manifest.py may import it. resolve.py and check_lock.py run in the manifests
        # pipeline and the bot, and never do.
        for name in sorted(n for n in os.listdir(os.path.join(SEED, "bin"))
                           if n.endswith(".py") and n != "bundle_manifest.py"):
            with open(os.path.join(SEED, "bin", name), encoding="utf-8") as fh:
                for line in fh:
                    self.assertFalse(re.match(r"\s*(import|from)\s+jsonschema\b", line), name)

    def test_release_image_is_built_by_built_images(self):
        built = _yaml("inventory", "group_vars", "all.yml")["bootstrap_built_images"]["release_tools"]
        self.assertEqual(built["repo"], "release-tools")
        self.assertEqual(built["context"], "lab/images/release-tools")
        self.assertEqual(built["inputs"], ["Containerfile"])
        self.assertRegex(built.get("digest", ""), r"^sha256:[0-9a-f]{64}$")

    def test_seed_entry_has_marker_and_title(self):
        host = _yaml("inventory", "host_vars", "vet-git01.yml")
        seeds = [s for s in host["gitlab_seeds"] if s["project"] == "release"]
        self.assertEqual(len(seeds), 1)
        seed = seeds[0]
        self.assertEqual(seed["marker"], ".gitlab-ci.yml")
        self.assertTrue(seed["title"].strip())
        self.assertEqual(seed["sources"], [{"dir": "lab/seed/release", "prefix": ""}])
        projects = {p["name"]: p for p in host["gitlab_projects"]}
        self.assertTrue(projects["release"]["pipeline_must_pass"])
        self.assertTrue(projects["release"]["description"].strip())
        # Every project the manifests pipeline clones lets its jobs in (Ruling E).
        allow = {(a["project"], a["allow"]) for a in host["gitlab_job_token_allowlist"]}
        for pair in (("catalog", "manifests"), ("catalog", "release"), ("bundles", "release"),
                     ("bundles", "manifests"), ("release", "manifests"), ("manifests", "release")):
            self.assertIn(pair, allow)
        # `promotions` is made by promotion_job.yml, not by gitlab.yml, so its entries live there (P3-6).
        self.assertFalse([a for a in allow if "promotions" in a])
        jobs = _text("playbooks", "release_job.yml")
        for allowed in ("release", "manifests"):
            self.assertRegex(jobs, r"project:\s*promotions,\s*allow:\s*%s\b" % allowed)

    def test_release_variables(self):
        servers = _yaml("inventory", "group_vars", "gitlab_servers.yml")
        self.assertIn("bootstrap_built_images.release_tools.repo", servers["gitlab_release_tools_image"])
        self.assertIn("bootstrap_built_images.release_tools.digest", servers["gitlab_release_tools_image"])
        self.assertEqual(servers["release_runner_tags"], ["release"])
        self.assertEqual(servers["release_runner_memory_mb"], 512)
        self.assertEqual(servers["release_schedule_cron"], "10 6 * * *")
        self.assertEqual(servers["release_runner_name"], "{{ inventory_hostname }}-release")
        gitlab = _text("playbooks", "gitlab.yml")
        self.assertEqual(gitlab.count("gitlab_release_tools_image"), 3)   # the pre-pull, and the variable's value and check
        self.assertIn("key: RELEASE_TOOLS_IMAGE", gitlab)
        self.assertNotIn("promotions", gitlab.replace("promotion_", ""))

    def test_runner_template_volumes_optional(self):
        text = _text("playbooks", "templates", "gitlab-runner-config.toml.j2")
        # A runner may set volumes. When it does, that is the volumes line. Otherwise nothing changes.
        self.assertIn("__runner.volumes", text)
        self.assertRegex(text, r'volumes = \{\{ \(?__runner\.volumes \| default\(\["/cache"\]\)')
        self.assertRegex(text, r'volumes = \{\{ \(?__runner\.volumes \| default\(\[\]\)')
        # The lines of the cache and no-volume cases are as before.
        self.assertIn('allowed_images = ["{{ __runner.image }}"]', text)
        self.assertIn("disable_cache = true", text)
        # Every runner play that does not set volumes keeps the old output.
        for name in ("release_job.yml", "vetting_job.yml", "promotion_job.yml", "intake_job.yml"):
            self.assertNotIn("volumes", _yaml("playbooks", name)[0]["vars"]["__runner"], name)

    def test_only_bundle_runner_mounts_bundles_rw(self):
        """Two runners have `volumes`: the bundle runner (staging read-write) and the media runner (staging
        read-only, and the media). Every other runner keeps the template's empty list (A28). The staging
        folder shares the label z, so a private label here would lock the other runner out."""
        mounts = {}
        folder = os.path.join(LAB, "playbooks")
        for name in sorted(os.listdir(folder)):
            if not name.endswith(".yml"):
                continue
            for play in _yaml("playbooks", name):
                runner = (play.get("vars") or {}).get("__runner") or {}
                if "volumes" in runner:
                    mounts[name] = runner["volumes"]
        self.assertEqual(list(mounts), ["bundle_job.yml", "media_job.yml"])
        self.assertEqual(mounts["bundle_job.yml"], ["{{ bundle_staging_dir }}:/bundles:rw,z"])
        self.assertEqual(mounts["media_job.yml"], ["{{ bundle_staging_dir }}:/bundles:ro,z",
                                                   "{{ transfer_media_mount }}:{{ transfer_media_mount }}:rw"])
        # `:/bundles` appears only in those two files, and in the media runner's only with :ro.
        for name in os.listdir(folder):
            if name.endswith(".yml") and name not in ("bundle_job.yml", "media_job.yml"):
                self.assertNotIn(":/bundles", _text("playbooks", name), name)
        self.assertNotRegex(_text("playbooks", "media_job.yml"), r":/bundles(?!:ro)")
        # Only the media runner mounts the media.
        for name, volumes in mounts.items():
            if name != "media_job.yml":
                self.assertNotIn("transfer_media_mount", str(volumes), name)
                self.assertNotIn("/media/transfer", str(volumes), name)
        self.assertNotIn("volumes", _yaml("playbooks", "release_job.yml")[0]["vars"]["__runner"])

    def test_media_runner_variables(self):
        servers = _yaml("inventory", "group_vars", "gitlab_servers.yml")
        self.assertEqual(servers["media_runner_name"], "{{ inventory_hostname }}-media")
        self.assertEqual(servers["media_runner_container"], "gitlab-runner-media")
        self.assertEqual(servers["media_runner_dir"], "/var/lib/gitlab-runner-media")
        self.assertEqual(servers["media_runner_tags"], ["media-write"])
        self.assertEqual(servers["media_runner_memory_mb"], 512)
        self.assertEqual(servers["media_transfers_branch"], "transfers")
        self.assertEqual(servers["media_bot"], "media-bot")
        self.assertEqual(servers["media_env_scope"], "media/*")
        self.assertEqual(servers["media_bot_token_file"],
                         "{{ lab_secrets_dir }}/{{ gitlab_secret_prefix }}{{ inventory_hostname }}-release-media-bot-token")
        # The job's environment name sits inside the variable's scope.
        env = _yaml("seed", "release", ".gitlab-ci.yml")["write-media"]["environment"]["name"]
        self.assertTrue(env.startswith(servers["media_env_scope"].rstrip("*")), env)
        # Told apart from the other runners and bots by container, folder and token file.
        for left, right in (("media_runner_container", "bundle_runner_container"),
                            ("media_runner_container", "release_runner_container"),
                            ("media_runner_dir", "bundle_runner_dir"), ("media_runner_dir", "release_runner_dir"),
                            ("media_bot_token_file", "release_record_bot_token_file"),
                            ("media_bot_token_file", "release_bot_token_file")):
            self.assertNotEqual(servers[left], servers[right], (left, right))

    def test_media_job_playbook(self):
        play = _yaml("playbooks", "media_job.yml")[0]
        text = _text("playbooks", "media_job.yml")
        self.assertEqual(play["hosts"], "vet-git01")
        runner = play["vars"]["__runner"]
        self.assertEqual(runner["name"], "{{ media_runner_name }}")
        self.assertEqual(runner["container"], "{{ media_runner_container }}")
        self.assertEqual(runner["memory_mb"], "{{ media_runner_memory_mb }}")
        self.assertEqual(runner["config_dir"], "{{ media_runner_dir }}/config")
        self.assertIs(runner["cache"], False)
        self.assertIs(runner["rootless"], False)
        self.assertEqual(runner["volumes"], ["{{ bundle_staging_dir }}:/bundles:ro,z",
                                             "{{ transfer_media_mount }}:{{ transfer_media_mount }}:rw"])
        # The image is pinned by digest, the mount path is /bundles, and the staging folder must already exist.
        self.assertIn("gitlab_release_tools_image is match", text)
        self.assertIn("bundle_mount_dir == '/bundles'", text)
        tasks = list(_walk(play["tasks"]))
        stat = [t for t in tasks if "bundle_staging_dir" in str(t.get("ansible.builtin.stat") or {})]
        self.assertEqual(len(stat), 1)
        self.assertIn("bundle_job.yml", text)   # the failure message names the play that makes the folder
        # The play does not make the staging folder: bundle_job.yml owns it.
        self.assertEqual([t for t in tasks if "bundle_staging_dir" in str(t.get("ansible.builtin.file") or {})], [])
        # A locked, protected-only project runner of the release project, with the one tag, no untagged jobs.
        reg = [t for t in tasks if "gitlab_runner_token.yml" in str(t.get("ansible.builtin.include_tasks", ""))]
        self.assertEqual(len(reg), 1)
        rr = reg[0]["vars"]["__rr"]
        self.assertEqual(rr["runner_type"], "project_type")
        self.assertEqual(rr["scope_id"], "{{ __release.json.id }}")
        self.assertEqual(rr["description"], "{{ media_runner_name }}")
        self.assertEqual(rr["settings"], {"tag_list": "{{ media_runner_tags }}", "run_untagged": False,
                                          "access_level": "ref_protected", "locked": True})
        self.assertIn("== 'online'", text)
        # `transfers` is made from main and protected like `builds`: push Developers, merge no one, no force push.
        posts = [t for t in tasks if (t.get("ansible.builtin.uri") or {}).get("method") == "POST"
                 and str(t["ansible.builtin.uri"].get("url", "")).endswith("/protected_branches")]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["ansible.builtin.uri"]["body"], {
            "name": "{{ media_transfers_branch }}", "push_access_level": 30, "merge_access_level": 0,
            "allow_force_push": False})
        creates = [t for t in tasks if str((t.get("ansible.builtin.uri") or {}).get("url", "")).endswith(
            "branches?branch={{ media_transfers_branch }}&ref=main")]
        self.assertEqual(len(creates), 1)
        self.assertEqual(creates[0]["ansible.builtin.uri"]["method"], "POST")
        # The media-bot token: write_repository only, Developer, in its own file.
        tokens = [t for t in tasks if "gitlab_bot_token.yml" in str(t.get("ansible.builtin.include_tasks", ""))]
        self.assertEqual(len(tokens), 1)
        self.assertEqual(tokens[0]["vars"]["__bt"], {
            "project_id": "{{ __release.json.id }}", "name": "{{ media_bot }}", "scopes": ["write_repository"],
            "access_level": 30, "file": "{{ media_bot_token_file }}"})
        # MEDIA_BOT_TOKEN: protected, masked, an env var, scoped to media/*, never at `*` (R13).
        variable = [t for t in tasks if t.get("name", "").startswith("CI variable")]
        self.assertEqual(len(variable), 1)
        uri = variable[0]["ansible.builtin.uri"]
        for want in ("'key': 'MEDIA_BOT_TOKEN'", "'protected': true", "'masked': true",
                     "'variable_type': 'env_var'", "'environment_scope': media_env_scope"):
            self.assertIn(want, uri["body"])
        self.assertIn("filter%5Benvironment_scope%5D", uri["url"])
        self.assertIn("__scope_q", uri["url"])
        self.assertIn("media_env_scope", play["vars"]["__scope_q"])
        star = [t for t in tasks if t.get("name", "").startswith("No MEDIA_BOT_TOKEN at the scope")]
        self.assertEqual(len(star), 1, "one task refuses a MEDIA_BOT_TOKEN at the scope *")
        self.assertIn("'*'", yaml.safe_dump(star[0]))
        # Every task that reads a token, the variables or a runner's config file hides its output. (An assert
        # prints only its own fail_msg, which holds no value, so it keeps its message.)
        for task in tasks:
            if "block" in task or "include_tasks" in task or "ansible.builtin.assert" in task:
                continue
            blob = yaml.safe_dump(task)
            if "__bot_token_value" in blob or "__ivars" in blob or "slurp" in blob:
                self.assertTrue(task.get("no_log"), task.get("name"))
        # No literal media path: the inventory's one value is used.
        self.assertNotIn("/media/transfer", text)

    def test_media_job_checks_pins_the_host_python(self):
        """A `connection: local` play leaks the control node's tools-container Python (/usr/local/bin/python3.14)
        onto vet-git01 for the plays after it. Every vet-git01 play that is not local pins the host's own."""
        plays = _yaml("playbooks", "media_job_checks.yml")
        remote = [p for p in plays if p.get("connection") != "local"]
        self.assertGreaterEqual(len(remote), 1, "the shapes play runs over ssh")
        for play in remote:
            self.assertEqual(play["hosts"], "vet-git01")
            self.assertEqual((play.get("vars") or {}).get("ansible_python_interpreter"), "/usr/bin/python3", play["name"])
        self.assertEqual(plays[0].get("connection"), "local")
        # media_job.yml is one play over ssh, with no local play before it: nothing leaks into it.
        media = _yaml("playbooks", "media_job.yml")
        self.assertEqual(len(media), 1)
        self.assertNotEqual(media[0].get("connection"), "local")

    def test_media_job_checks_playbook(self):
        plays = _yaml("playbooks", "media_job_checks.yml")
        text = _text("playbooks", "media_job_checks.yml")
        self.assertTrue(all(p["hosts"] == "vet-git01" for p in plays))
        for tag in ("runner", "branch", "token", "variable", "shapes"):
            self.assertIn("tags: [%s]" % tag, text)
        # The token check calls the self endpoint and shows the status only.
        self.assertIn("personal_access_tokens/self", text)
        for task in (t for p in plays for t in _walk(p["tasks"])):
            if "block" in task or "ansible.builtin.assert" in task:   # an assert prints only its own message
                continue
            blob = yaml.safe_dump(task)
            if "slurp" in blob or "media_bot_token_file" in blob or "grep" in blob or "__vars" in blob:
                self.assertTrue(task.get("no_log"), task.get("name"))
        # The three shapes (A28), built from the inventory so no read-write mount is spelled out here.
        for word in ("media_runner_dir", "bundle_runner_dir", "bundle_staging_dir", "transfer_media_mount"):
            self.assertIn(word, text)
        self.assertNotIn(":/bundles", text)
        self.assertNotIn("/media/transfer", text)
        # The branch and the variable.
        for want in ("== [30]", "== [0]", "allow_force_push", "media_env_scope", "masked", "protected"):
            self.assertIn(want, text)

    def test_bundle_runner_variables(self):
        servers = _yaml("inventory", "group_vars", "gitlab_servers.yml")
        self.assertEqual(servers["bundle_runner_tags"], ["bundle"])
        self.assertEqual(servers["bundle_runner_memory_mb"], 1536)   # oc-mirror peaked at 1,060 MiB (Ruling S4-D5)
        self.assertEqual(servers["bundle_staging_dir"], "/var/lib/sc-bundles")
        self.assertEqual(servers["bundle_mount_dir"], "/bundles")
        self.assertEqual(servers["bundle_runner_name"], "{{ inventory_hostname }}-bundle")
        self.assertEqual(servers["bundle_runner_container"], "gitlab-runner-bundle")
        self.assertEqual(servers["bundle_runner_dir"], "/var/lib/gitlab-runner-bundle")
        self.assertEqual(servers["release_runner_memory_mb"], 512)
        self.assertEqual(servers["release_record_bot"], "release-bot")
        self.assertIn("release-bot-token", servers["release_record_bot_token_file"])
        self.assertNotEqual(servers["release_record_bot_token_file"], servers["release_bot_token_file"])
        # The two runners and their containers are told apart by name.
        self.assertNotEqual(servers["bundle_runner_container"], servers["release_runner_container"])
        self.assertNotEqual(servers["bundle_runner_dir"], servers["release_runner_dir"])

    def test_bundle_job_playbook(self):
        play = _yaml("playbooks", "bundle_job.yml")[0]
        text = _text("playbooks", "bundle_job.yml")
        runner = play["vars"]["__runner"]
        self.assertEqual(runner["name"], "{{ bundle_runner_name }}")
        self.assertEqual(runner["container"], "{{ bundle_runner_container }}")
        self.assertEqual(runner["memory_mb"], "{{ bundle_runner_memory_mb }}")
        self.assertIs(runner["cache"], False)
        self.assertIs(runner["rootless"], False)
        # The staging folder: 0750, made before the runner starts.
        tasks = list(_walk(play["tasks"]))
        folder = [t for t in tasks if "bundle_staging_dir" in str(t.get("ansible.builtin.file", ""))]
        self.assertEqual(len(folder), 1)
        self.assertEqual(folder[0]["ansible.builtin.file"]["mode"], "0750")
        self.assertEqual(folder[0]["ansible.builtin.file"]["state"], "directory")
        # A locked, protected-only runner with the one tag, registered on the release project.
        reg = [t for t in tasks if "gitlab_runner_token.yml" in str(t.get("ansible.builtin.include_tasks", ""))]
        self.assertEqual(len(reg), 1)
        rr = reg[0]["vars"]["__rr"]
        self.assertEqual(rr["runner_type"], "project_type")
        self.assertEqual(rr["scope_id"], "{{ __release.json.id }}")
        self.assertEqual(rr["settings"], {"tag_list": "{{ bundle_runner_tags }}", "run_untagged": False,
                                          "access_level": "ref_protected", "locked": True})
        self.assertEqual(rr["description"], "{{ bundle_runner_name }}")
        # It checks the runner is online, and what its settings are.
        self.assertIn("== 'online'", text)
        self.assertIn("bundle_runner_tags", text)
        self.assertIn("ref_protected", text)
        # The job image is pinned by digest, as for the release runner.
        self.assertIn("gitlab_release_tools_image is match", text)

    def test_release_job_makes_the_record_bot_and_the_builds_branch(self):
        play = _yaml("playbooks", "release_job.yml")[0]
        tokens = _record_token_tasks()
        self.assertEqual(len(tokens), 1)
        self.assertEqual(tokens[0]["vars"]["__bt"], {
            "project_id": "{{ __ids[release_project] }}", "name": "{{ release_record_bot }}",
            "scopes": ["write_repository"], "access_level": 30, "file": "{{ release_record_bot_token_file }}"})
        variables = _ci_vars()
        self.assertTrue(variables["RELEASE_BOT_TOKEN"]["protected"])
        self.assertTrue(variables["RELEASE_BOT_TOKEN"]["masked"])
        self.assertEqual(variables["RELEASE_BOT_TOKEN"]["type"], "env_var")
        # `builds`: Developers push, no one merges, no force push.
        self.assertEqual(play["vars"]["__builds_branch"], "builds")
        posts = [t for t in _walk(play["tasks"]) if (t.get("ansible.builtin.uri") or {}).get("method") == "POST"
                 and str((t["ansible.builtin.uri"]).get("url", "")).endswith("/protected_branches")]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["ansible.builtin.uri"]["body"], {
            "name": "{{ __builds_branch }}", "push_access_level": 30, "merge_access_level": 0,
            "allow_force_push": False})

    def test_the_bot_may_not_make_projects(self):
        """M5: a stolen token must not be able to make personal projects."""
        tasks = []

        def walk(items):
            for task in items:
                tasks.append(task)
                walk(task.get("block") or [])
        walk(_yaml("playbooks", "release_job.yml")[0]["tasks"])
        uri = lambda t: t.get("ansible.builtin.uri") or {}  # noqa: E731
        users = [(i, t) for i, t in enumerate(tasks) if "/users/{{ __bot_id }}" in str(uri(t).get("url", ""))
                 and "personal_access_tokens" not in str(uri(t).get("url", ""))]
        reads = [(i, t) for i, t in users if uri(t).get("method", "GET") == "GET"]
        writes = [(i, t) for i, t in users if uri(t).get("method") == "PUT"]
        self.assertEqual((len(reads), len(writes)), (1, 1), "one read and one change of the bot's user")
        (read_at, read), (write_at, write) = reads[0], writes[0]
        self.assertLess(read_at, write_at, "read first, then change")
        self.assertEqual(uri(write)["body"], {"projects_limit": 0})
        self.assertIn("projects_limit", str(write["when"]))   # idempotent: only when it differs
        self.assertIn(read["register"], str(write["when"]))
        self.assertTrue(read.get("no_log") and write.get("no_log"))
        self.assertTrue(write.get("changed_when"))

    def test_release_job_playbook(self):
        play = _text("playbooks", "release_job.yml")
        self.assertIn("release_schedule_active", play)
        self.assertIn("{{ release_schedule_cron }}", play)
        self.assertIn("propose-locks daily", play)
        for text in ("manifest-bot", "ref_protected", "364 * 86400", "approved-docker"):
            self.assertIn(text, play)
        # The play only reads `promotions`: it never changes the project's settings.
        self.assertNotIn("main_push_level", play)
        # Ruling E: the bot is Developer on manifests only, Reporter on the rest, so it can open
        # MRs there but merge nothing. The manifest-bot token has the api scope alone.
        roles = {row["project"]: row["level"] for row in _yaml("playbooks", "release_job.yml")[0]["vars"]["__bot_roles"]}
        self.assertEqual(roles, {"manifests": 30, "catalog": 20, "promotions": 20, "bundles": 20,
                                 "{{ release_project }}": 20})
        # M5: `api` alone is enough for a personal token's Git-over-HTTP push (GitLab's token scope docs).
        # That holds for the manifest-bot task. The release-bot task has write_repository, because the build
        # record push needs it, and write_repository appears nowhere else in the play.
        self.assertEqual(re.findall(r"scopes: \[(.*)\]", play), ["api", "write_repository"])
        record = _record_token_tasks()
        self.assertEqual(len(record), 1)
        self.assertEqual(record[0]["vars"]["__bt"]["name"], "{{ release_record_bot }}")
        # A task with a block is its tasks' parent, so only the tasks that do the work are looked at.
        others = [t for t in _walk(_yaml("playbooks", "release_job.yml")[0]["tasks"])
                  if "block" not in t and t["name"] != record[0]["name"]]
        self.assertGreater(len(others), 20)
        for task in others:
            self.assertNotIn("write_repository", yaml.safe_dump(task))
        # An older token with both scopes is made again, so the narrower one takes its place.
        self.assertRegex(play, r"__token_check\.json\.scopes")
        # Secrets are protected and masked. The CA is a protected file. Every project variable is protected
        # (RELEASE_TOOLS_IMAGE is a group variable, set by gitlab.yml, so MR pipelines can use it).
        variables = _ci_vars()
        for key in ("MANIFEST_BOT_TOKEN", "NEXUS_PASSWORD", "RELEASE_BOT_TOKEN"):
            self.assertTrue(variables[key]["protected"] and variables[key]["masked"], key)
        # The CA, the Nexus user and the endpoints are in bot.json (Ruling AK), so no project variable holds them.
        # RELEASE_BOT_TOKEN is the build job's second secret: it pushes the build record.
        self.assertEqual(sorted(variables), ["MANIFEST_BOT_TOKEN", "NEXUS_PASSWORD", "RELEASE_BOT_TOKEN"])
        self.assertEqual(_yaml("inventory", "group_vars", "gitlab_servers.yml")["release_nexus_user"], "bundle")
        self.assertNotIn("RELEASE_TOOLS_IMAGE", variables)
        for key, item in variables.items():
            self.assertTrue(item["protected"], key)
        # The playbook stops before it touches anything if the image has no digest.
        self.assertIn("gitlab_release_tools_image is match", play)


if __name__ == "__main__":
    unittest.main()
