"""Tests for the Renovate wiring in the lab (story P1-F1-S10, #203, Task 5).

    lab/run-tools.sh python3 -m unittest discover -s lab/tests -p test_renovate_wiring.py -v

They read YAML, text and one Jinja template. They run no playbook and touch no host.
The runner template must give the same bytes as before for every runner that has no
`extra_runners` (the fixtures in lab/tests/fixtures were rendered from main's template
before the change). They need PyYAML and Jinja2, so they run in the tools image.
"""
import json
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
LAB = ROOT / "lab"
TEMPLATE = LAB / "playbooks" / "templates" / "gitlab-runner-config.toml.j2"
FIXTURES = LAB / "tests" / "fixtures"
SEED = LAB / "seed" / "dmz-renovate"

RENOVATE_INDEX = "sha256:cc6ccdcfbb697d84cdf0d9fdc49bae3f3817a0af1cf93d95b574929968fe867c"
RENOVATE_AMD64 = "sha256:662b94b29e59cc568feec138b3a95ae160c186dde996ad6bd7c32120efe1ece2"
ACQUIRE_TOOLS = "registry.invalid:5000/bootstrap/acquire-tools@sha256:" + "a" * 64
RENOVATE_REF = "registry.invalid:5000/bootstrap/renovate@" + RENOVATE_AMD64
HELPER = "registry.invalid:5000/bootstrap/gitlab-runner-helper@sha256:" + "b" * 64


def read(path):
    return Path(path).read_text(encoding="utf-8")


def load_yaml(path):
    return yaml.safe_load(read(path))


def render(template_text, **ctx):
    """Render like Ansible's template module: trim_blocks on, to_json as in Ansible for plain lists."""
    try:
        import jinja2
    except ImportError:  # GitHub's job image has no jinja2; the lab's ansible image does
        raise unittest.SkipTest("jinja2 is not installed")
    env = jinja2.Environment(trim_blocks=True, keep_trailing_newline=True, undefined=jinja2.Undefined)
    env.filters["to_json"] = json.dumps
    return env.from_string(template_text).render(**ctx)


def acquire_ctx(**runner_extra):
    runner = {
        "name": "acquire01-acquire", "zone": "DMZ, rootless",
        "registered_to": "dmz-git01's supply-chain/acquire project",
        "url": "https://dmz-git01.lab.invalid", "image": ACQUIRE_TOOLS,
        "config_dir": "/var/home/gitlab-runner/runner", "rootless": True, "cache": False,
    }
    runner.update(runner_extra)
    return {"ansible_managed": "Ansible managed", "inventory_hostname": "acquire01",
            "__runner": runner, "__runner_token": "glrt-ACQUIRETOKEN",
            "gitlab_runner_helper_image": HELPER}


def cached_ctx():
    """The shape of a cached, memory-capped runner (the bundle runner's)."""
    ctx = acquire_ctx(name="vet-git01-bundle", zone="vetting enclave", rootless=False, cache=True,
                      memory_mb=512, volumes=["/srv/bundles:/bundles:rw,z"])
    ctx["inventory_hostname"] = "vet-git01"
    return ctx


def renovate_runner():
    return {"name": "acquire01-renovate", "token": "glrt-RENOVATETOKEN", "image": RENOVATE_REF,
            "allowed_images": [RENOVATE_REF, ACQUIRE_TOOLS]}


def runner_blocks(text):
    """The text of each [[runners]] block, in order."""
    return ["[[runners]]" + part for part in text.split("[[runners]]")[1:]]


def tasks_of(play_or_list):
    """Every task in a list of tasks, blocks included."""
    out = []
    for task in play_or_list or []:
        out.append(task)
        for key in ("block", "rescue", "always"):
            out.extend(tasks_of(task.get(key)))
    return out


def module_args(task, name):
    """The arguments of a task's module (`name` or `ansible.builtin.<name>`), or None."""
    return task.get(name, task.get("ansible.builtin." + name))


def all_tasks(path):
    out = []
    data = load_yaml(path)
    if data and "tasks" not in data[0] and "hosts" not in data[0]:
        return tasks_of(data)           # a tasks file
    for play in data:
        out.extend(tasks_of(play.get("tasks")))
        out.extend(tasks_of(play.get("pre_tasks")))
    return out


class RunnerTemplate(unittest.TestCase):
    def test_no_extra_runners_renders_the_same_bytes(self):
        text = read(TEMPLATE)
        self.assertEqual(render(text, **acquire_ctx()), read(FIXTURES / "runner-config-acquire.toml"))

    def test_cached_runner_renders_the_same_bytes(self):
        text = read(TEMPLATE)
        self.assertEqual(render(text, **cached_ctx()), read(FIXTURES / "runner-config-cached.toml"))

    def test_empty_extra_runners_changes_nothing(self):
        text = read(TEMPLATE)
        self.assertEqual(render(text, **acquire_ctx(extra_runners=[])),
                         read(FIXTURES / "runner-config-acquire.toml"))

    def test_extra_runner_adds_a_second_block_and_keeps_the_first(self):
        text = read(TEMPLATE)
        base = read(FIXTURES / "runner-config-acquire.toml")
        out = render(text, **acquire_ctx(extra_runners=[renovate_runner()]))
        # The acquire block, byte for byte, then one more block.
        self.assertTrue(out.startswith(base), "the acquire [[runners]] block changed")
        blocks = runner_blocks(out)
        self.assertEqual(len(blocks), 2)
        second = blocks[1]
        self.assertIn('name = "acquire01-renovate"', second)
        self.assertIn('token = "glrt-RENOVATETOKEN"', second)
        self.assertIn('url = "https://dmz-git01.lab.invalid"', second)
        self.assertIn('tls-ca-file = "/etc/gitlab-runner/certs/lab-ca.crt"', second)
        self.assertIn('allowed_images = ["%s", "%s"]' % (RENOVATE_REF, ACQUIRE_TOOLS), second)
        self.assertIn('pull_policy = ["never"]', second)
        self.assertIn('allowed_pull_policies = ["never"]', second)
        self.assertIn("privileged = false", second)
        self.assertIn("disable_cache = true", second)
        self.assertIn("volumes = []", second)
        self.assertIn('helper_image = "%s"' % HELPER, second)
        self.assertNotIn("glrt-ACQUIRETOKEN", second)
        self.assertNotIn("glrt-RENOVATETOKEN", blocks[0])
        # An empty allowed_services would allow any service image, so it names the job image.
        self.assertIn('allowed_services = ["%s"]' % RENOVATE_REF, second)

    def test_the_other_runner_plays_do_not_set_extra_runners(self):
        for name in ("gitlab.yml", "intake_job.yml", "release_job.yml", "vetting_job.yml", "promotion_job.yml",
                     "bundle_job.yml", "media_job.yml"):
            self.assertNotIn("extra_runners", read(LAB / "playbooks" / name), name)

    def test_acquire_runner_play_sets_it_from_the_renovate_registration(self):
        play = load_yaml(LAB / "playbooks" / "acquire_runner.yml")[0]
        extra = play["vars"]["__runner"]["extra_runners"]
        self.assertEqual(len(extra), 1)
        self.assertEqual(extra[0]["name"], "{{ renovate_runner_name }}")
        self.assertEqual(extra[0]["allowed_images"], "{{ renovate_runner_images }}")
        self.assertIn("__renovate_runner_token", extra[0]["token"])


class Inventory(unittest.TestCase):
    def test_renovate_image_is_a_bootstrap_image_by_digest(self):
        images = load_yaml(LAB / "inventory" / "group_vars" / "all.yml")["bootstrap_images"]
        img = images["renovate"]
        self.assertEqual(img["repo"], "renovate")
        self.assertEqual(img["tag"], "44.256.0")
        self.assertEqual(img["src"], "ghcr.io/renovatebot/renovate:44.256.0@" + RENOVATE_INDEX)
        # The digest is the amd64 manifest inside the index, as for the other bootstrap images.
        self.assertEqual(img["digest"], RENOVATE_AMD64)
        ref = load_yaml(LAB / "inventory" / "group_vars" / "all.yml")["renovate_job_image"]
        self.assertIn("bootstrap_images.renovate.digest", ref)
        self.assertIn("@", ref)

    def test_runner_variables(self):
        acq = load_yaml(LAB / "inventory" / "group_vars" / "acquire.yml")
        self.assertEqual(acq["renovate_runner_name"], "{{ inventory_hostname }}-renovate")
        self.assertEqual(acq["renovate_runner_project"], "renovate")
        self.assertEqual(acq["renovate_runner_tags"], ["dmz", "renovate"])
        # By digest, and only these two.
        self.assertEqual(acq["renovate_runner_images"], ["{{ renovate_job_image }}", "{{ acquire_job_image }}"])
        self.assertNotEqual(acq["renovate_runner_tags"], acq["acquire_runner_tags"])
        self.assertEqual(acq["acquire_runner_tags"], ["dmz", "acquire"])
        self.assertEqual(acq["acquire_runner_name"], "{{ inventory_hostname }}-acquire")

    def test_schedule_is_daily_at_15_utc_and_active(self):
        sch = load_yaml(LAB / "inventory" / "group_vars" / "acquire.yml")["renovate_schedule"]
        self.assertEqual(sch["cron"], "0 15 * * *")
        self.assertIs(sch["active"], True)
        self.assertTrue(sch["description"].strip())

    def test_dmz_project_and_seed(self):
        host = load_yaml(LAB / "inventory" / "host_vars" / "dmz-git01.yml")
        projects = {p["name"]: p for p in host["gitlab_projects"]}
        self.assertIn("renovate", projects)
        self.assertTrue(projects["renovate"]["description"].strip())
        self.assertFalse(projects["renovate"]["pipeline_must_pass"])
        seeds = [s for s in host["gitlab_seeds"] if s["project"] == "renovate"]
        self.assertEqual(len(seeds), 1)
        self.assertEqual(seeds[0]["marker"], ".gitlab-ci.yml")
        self.assertEqual(seeds[0]["sources"], [{"dir": "lab/seed/dmz-renovate", "prefix": ""}])
        self.assertTrue(seeds[0]["title"].strip())
        # The catalog seed and its marker are untouched: renovate.json reaches the live catalog by an MR (Task 7).
        catalog = [s for s in host["gitlab_seeds"] if s["project"] == "catalog"][0]
        self.assertEqual(catalog["marker"], "catalog/README.md")
        # The bot's token is kept in the lab secrets folder, never in the repo.
        self.assertTrue(host["renovate_bot_token_file"].startswith("{{ lab_secrets_dir }}/"))
        self.assertEqual(host["renovate_bot"], "renovate-bot")


class SeedFiles(unittest.TestCase):
    def test_config_js(self):
        text = read(SEED / "config.js")
        for want in ('platform: "gitlab"', "process.env.CI_API_V4_URL", 'repositories: ["supply-chain/catalog"]',
                     "onboarding: false", 'requireConfig: "required"',
                     'gitAuthor: "renovate-bot <renovate-bot@lab.invalid>"', "allowedCommands: []"):
            self.assertIn(want, text)
        self.assertNotIn("glpat", text)
        self.assertNotRegex(text, r"token\s*:")   # the token comes from RENOVATE_TOKEN in the environment

    def test_ci_jobs(self):
        ci = load_yaml(SEED / ".gitlab-ci.yml")
        self.assertEqual(ci["stages"], ["renovate", "finish"])
        ren, fin = ci["renovate"], ci["finish-bumps"]
        # Both jobs inherit the tags from `default`, as the acquire pipeline's do.
        self.assertEqual(ci["default"]["tags"], ["dmz", "renovate"])
        for job in (ren, fin):
            self.assertNotIn("tags", job)
        # The runner decides the image; the job asks for these two by variable (set by renovate_bot.yml).
        self.assertEqual(ren["image"]["name"], "$RENOVATE_IMAGE")
        self.assertEqual(ren["image"]["entrypoint"], [""])
        self.assertEqual(fin["image"], "$ACQUIRE_TOOLS_IMAGE")
        self.assertEqual(fin["needs"], ["renovate"])
        self.assertEqual(ren["stage"], "renovate")
        self.assertEqual(fin["stage"], "finish")

    def test_ci_runs_only_from_protected_main(self):
        rules = load_yaml(SEED / ".gitlab-ci.yml")["workflow"]["rules"]
        text = rules[0]["if"]
        for want in ("$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH", '$CI_COMMIT_REF_PROTECTED == "true"',
                     '$CI_PIPELINE_SOURCE == "schedule"', '$CI_PIPELINE_SOURCE == "web"'):
            self.assertIn(want, text)
        self.assertNotIn('"push"', text)

    def test_renovate_job_trusts_the_lab_ca_for_node_and_git(self):
        env = load_yaml(SEED / ".gitlab-ci.yml")["renovate"]["variables"]
        self.assertEqual(env["NODE_EXTRA_CA_CERTS"], "$CI_SERVER_TLS_CA_FILE")
        self.assertEqual(env["GIT_SSL_CAINFO"], "$CI_SERVER_TLS_CA_FILE")
        self.assertEqual(env["RENOVATE_CONFIG_FILE"], "$CI_PROJECT_DIR/config.js")
        self.assertEqual(load_yaml(SEED / ".gitlab-ci.yml")["renovate"]["script"], ["renovate"])

    def test_finish_job_runs_the_finisher_on_a_catalog_clone(self):
        job = load_yaml(SEED / ".gitlab-ci.yml")["finish-bumps"]
        self.assertEqual(job["variables"]["GIT_SSL_CAINFO"], "$CI_SERVER_TLS_CA_FILE")
        # Every line must be a string: an unquoted "Authorization: Basic" would parse as a mapping.
        self.assertTrue(all(isinstance(line, str) for line in job["script"]), job["script"])
        script = "\n".join(job["script"])
        self.assertIn("python3 catalog/tools/finish_bump.py --repo", script)
        self.assertIn('--api "$CI_API_V4_URL"', script)
        self.assertIn("--project supply-chain/catalog", script)
        # The clone is of the catalog, not of this project.
        self.assertIn("supply-chain/catalog.git", script)
        # The token goes in a header through the environment: never in a URL, never printed.
        self.assertIn("GIT_CONFIG_KEY_0=http.extraHeader", script)
        self.assertNotRegex(script, r"https?://[^ \"']*(oauth2|RENOVATE_TOKEN|@)")
        self.assertNotRegex(script, r"echo[^\n]*(RENOVATE_TOKEN|auth)")
        self.assertNotIn("set -x", script)
        self.assertNotIn("git config", script)       # nothing stored in a git config file
        for line in script.splitlines():
            if "git clone" in line:
                self.assertNotIn("RENOVATE_TOKEN", line)
                self.assertNotIn("$auth", line)

    def test_no_secret_is_written_in_the_seed(self):
        for path in SEED.rglob("*"):
            if path.is_file():
                text = read(path)
                self.assertNotRegex(text, r"glpat-|glrt-|BEGIN [A-Z ]*PRIVATE KEY", str(path))

    def test_readme_says_what_it_is(self):
        text = read(SEED / "README.md")
        for sentence in re.split(r"(?<=[.!?])\s+", re.sub(r"[`#*]|\n+", " ", text)):
            self.assertLessEqual(len(sentence.split()), 30, sentence)
        self.assertIn("RENOVATE_TOKEN", text)
        self.assertNotRegex(text, r"(?i)military|government")


class BotPlaybook(unittest.TestCase):
    PATH = LAB / "playbooks" / "renovate_bot.yml"
    # Variables that hold the token or its file. A task that names one must have no_log, and no debug may.
    SECRET_WORDS = ("__bot_token", "bot_token_value", "renovate_bot_token_file", "__new_token", "__token_check",
                    "__ci_vars", "__as_bot", "__vars_now")

    def test_play_runs_on_dmz_git01(self):
        play = load_yaml(self.PATH)[0]
        self.assertEqual(play["hosts"], "dmz-git01")
        block = [t for t in play["tasks"] if "block" in t][0]
        self.assertIn("gitlab_api_token", yaml.safe_dump(block["module_defaults"]))
        self.assertEqual(block["delegate_to"], "localhost")

    def test_the_token_is_a_developer_token_on_catalog_with_api_and_write_repository(self):
        text = read(self.PATH)
        self.assertIn("tasks/gitlab_bot_token.yml", text)
        bt = None
        for task in all_tasks(self.PATH):
            if "gitlab_bot_token" in str(module_args(task, "include_tasks")):
                bt = task["vars"]["__bt"]
        self.assertIsNotNone(bt)
        self.assertEqual(bt["name"], "{{ renovate_bot }}")
        self.assertEqual(bt["scopes"], ["api", "write_repository"])
        self.assertEqual(bt["access_level"], 30)
        self.assertEqual(bt["file"], "{{ renovate_bot_token_file }}")
        self.assertIn("catalog", yaml.safe_dump(bt["project_id"]))

    def test_the_variable_is_masked_and_protected(self):
        play = load_yaml(self.PATH)[0]
        ci_vars = {v["key"]: v for v in play["vars"]["__ci_vars"]}
        tok = ci_vars["RENOVATE_TOKEN"]
        self.assertIs(tok["protected"], True)
        self.assertIs(tok["masked"], True)
        self.assertEqual(tok["type"], "env_var")
        self.assertEqual(ci_vars["RENOVATE_IMAGE"]["value"], "{{ renovate_job_image }}")
        self.assertEqual(ci_vars["ACQUIRE_TOOLS_IMAGE"]["value"], "{{ __acquire_tools_image }}")
        self.assertIn("acquire_job_image", play["vars"]["__acquire_tools_image"])
        for key in ("RENOVATE_IMAGE", "ACQUIRE_TOOLS_IMAGE"):
            self.assertIs(ci_vars[key]["masked"], False)

    def test_every_task_that_touches_the_token_has_no_log(self):
        tasks = all_tasks(self.PATH)
        self.assertGreater(len(tasks), 5)
        for task in tasks:
            if module_args(task, "include_tasks") or "block" in task:
                continue
            dump = yaml.safe_dump(task)
            if any(word in dump for word in self.SECRET_WORDS):
                self.assertIs(task.get("no_log"), True, task.get("name"))

    def test_the_helper_tasks_keep_no_log_on_every_token_step(self):
        for task in all_tasks(LAB / "playbooks" / "tasks" / "gitlab_bot_token.yml"):
            if any(word in yaml.safe_dump(task) for word in ("token", "__new_token", "__token_file")):
                if "block" not in task:
                    self.assertIs(task.get("no_log"), True, task.get("name"))

    def test_it_keeps_no_copy_outside_the_secrets_folder(self):
        for task in all_tasks(self.PATH):
            module = module_args(task, "copy") or {}
            if module:
                self.assertIn("renovate_bot_token_file", module.get("dest", ""))
            # Nothing prints the token.
            if module_args(task, "debug"):
                dump = yaml.safe_dump(module_args(task, "debug"))
                for word in self.SECRET_WORDS:
                    self.assertNotIn(word, dump)

    def test_rotation_is_a_flag(self):
        text = read(self.PATH)
        self.assertIn("renovate_rotate", text)
        self.assertIn("-e renovate_rotate=true", text)


class AcquireRunnerPlay(unittest.TestCase):
    PATH = LAB / "playbooks" / "acquire_runner.yml"

    def test_images_include_the_renovate_image(self):
        play = load_yaml(self.PATH)[0]
        images = play["vars"]["__images"]
        self.assertIn("{{ renovate_job_image }}", images)
        self.assertIn("{{ acquire_job_image }}", images)
        self.assertIn("{{ gitlab_runner_image }}", images)

    def test_the_renovate_runner_is_registered_in_the_renovate_project(self):
        found = None
        for task in all_tasks(self.PATH):
            if "gitlab_runner_token" in str(module_args(task, "include_tasks")):
                rr = task["vars"]["__rr"]
                if "renovate" in yaml.safe_dump(rr):
                    found = rr
        self.assertIsNotNone(found)
        self.assertEqual(found["description"], "{{ renovate_runner_name }}")
        self.assertEqual(found["config_name"], "{{ renovate_runner_name }}")
        self.assertEqual(found["runner_type"], "project_type")
        self.assertIn("__renovate_project", found["scope_id"])
        settings = found["settings"]
        self.assertEqual(settings["tag_list"], "{{ renovate_runner_tags }}")
        self.assertIs(settings["run_untagged"], False)
        self.assertEqual(settings["access_level"], "ref_protected")
        self.assertIs(settings["locked"], True)

    def test_the_acquire_runner_registration_is_unchanged(self):
        text = read(self.PATH)
        acq = re.search(r"- name: Runner token \(registered through the API\)\n(.*?)\n        - name:", text, re.S).group(1)
        self.assertIn("description: \"{{ acquire_runner_name }}\"", acq)
        self.assertIn("scope_id: \"{{ __project.json.id }}\"", acq)
        self.assertIn("tag_list: \"{{ acquire_runner_tags }}\"", acq)
        self.assertNotIn("config_name", acq)

    def test_the_token_helper_picks_the_named_block(self):
        text = read(LAB / "playbooks" / "tasks" / "gitlab_runner_token.yml")
        self.assertIn("__rr.config_name", text)
        self.assertIn("[[runners]]", text)

    def test_the_header_lab_order_has_the_registry_step(self):
        head = read(self.PATH).split("\n- name:")[0]
        order = [head.index(x) for x in ("gitlab.yml", "renovate_bot.yml", "gitlab_seed.yml",
                                          "bootstrap_images.yml", "this playbook")]
        self.assertEqual(order, sorted(order))
        # Both GitLab steps must stay scoped to dmz-git01; an unscoped run would touch every GitLab.
        lines = head.splitlines()
        for marker in ("gitlab.yml", "gitlab_seed.yml"):
            line = next((x for x in lines if marker in x), "")
            self.assertIn("--limit dmz-git01", line, marker)

    def test_the_renovate_schedule_uses_the_shared_schedule_task(self):
        sched = None
        for task in all_tasks(self.PATH):
            if "acquire_schedule" in str(module_args(task, "include_tasks")):
                if "renovate" in yaml.safe_dump(task):
                    sched = task
        self.assertIsNotNone(sched)
        self.assertEqual(sched["vars"]["__sch"], "{{ renovate_schedule }}")
        self.assertIn("__renovate_project", sched["vars"]["__project"])
        self.assertIn("__renovate_schedules", sched["vars"]["__schedules"])


class ChecksPlaybook(unittest.TestCase):
    TEXT = read(LAB / "playbooks" / "acquire_runner_checks.yml")

    def test_checks_the_renovate_registration_and_schedule(self):
        for want in ("renovate_runner_name", "renovate_runner_tags", "renovate_schedule.cron",
                     "access_level == 'ref_protected'", "RENOVATE_TOKEN"):
            self.assertIn(want, self.TEXT)

    def test_checks_the_acquire_registration_is_unchanged(self):
        self.assertIn("acquire registration unchanged", self.TEXT)
        self.assertIn("acquire_runner_tags", self.TEXT)

    def test_no_task_can_print_a_runner_token(self):
        """A failing task prints its loop item. The verify replies hold each runner's glrt- token, so
        any task that uses them or the token list must hide its output or loop over ids only."""
        for task in all_tasks(LAB / "playbooks" / "acquire_runner_checks.yml"):
            dump = yaml.safe_dump(task)
            uses_list = re.search(r"__tokens(?![A-Za-z0-9_])", dump) is not None
            if not uses_list and "__verified" not in dump:
                continue
            if "Renovate |" not in str(task.get("name")):
                continue
            if task.get("no_log") is True:
                continue
            if uses_list and "set_fact" not in dump:
                self.fail("%s uses the token list without no_log" % task["name"])
            self.assertIn("map(attribute='id')", str(task.get("loop")), task["name"])
            self.assertNotIn("item.json", dump, task["name"])

    def test_the_runners_in_gitlab_loop_holds_ids_only(self):
        tasks = [t for t in all_tasks(LAB / "playbooks" / "acquire_runner_checks.yml")
                 if t.get("name") == "Renovate | The runners in GitLab"]
        self.assertEqual(len(tasks), 1)
        self.assertNotIn("__verified.results }}", tasks[0]["loop"])
        self.assertIn("map(attribute='id')", tasks[0]["loop"])
        self.assertEqual(tasks[0]["loop_control"]["label"], "runner {{ item }}")

    def test_parses(self):
        plays = load_yaml(LAB / "playbooks" / "acquire_runner_checks.yml")
        self.assertTrue(any("renovate" in p["name"].lower() for p in plays))


if __name__ == "__main__":
    unittest.main()
