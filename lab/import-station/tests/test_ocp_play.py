"""Text tests for the ocp-load checks playbook (P1-F8-S5, #176): lab/playbooks/ocp_load_checks.yml.

The playbook runs live, and a live run costs a trip to the lab and a 5 GB archive on a small host. These tests
read the YAML and pin the slips that would waste that trip: a typed digest, a typed count, a skopeo call with a
login, a read that does nothing under --check, and a test folder that is left behind.
"""
import json
import os
import re
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
PLAYBOOKS = os.path.join(HERE, "..", "..", "playbooks")
CHECKS = os.path.join(PLAYBOOKS, "ocp_load_checks.yml")

COMMAND_MODULES = ("ansible.builtin.command", "command", "ansible.builtin.shell", "shell")
URI_MODULES = ("ansible.builtin.uri", "uri")


def load():
    with open(CHECKS, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def raw_text():
    with open(CHECKS, encoding="utf-8") as fh:
        return fh.read()


def walk(tasks, become):
    """Yield (task, effective become) for every task, blocks included. A task takes the nearest `become`."""
    for task in tasks or []:
        here = task.get("become", become)
        yield task, here
        for part in ("block", "rescue", "always"):
            if part in task:
                for pair in walk(task[part], here):
                    yield pair


def all_tasks(plays=None):
    for play in plays or load():
        top = play.get("become", False)
        for section in ("pre_tasks", "tasks", "post_tasks"):
            for pair in walk(play.get(section), top):
                yield play, pair


def module_of(task, names):
    for name in names:
        if name in task:
            return task[name]
    return None


def includes(task):
    return task.get("ansible.builtin.include_tasks") or task.get("include_tasks")


def imports(task):
    return task.get("ansible.builtin.import_tasks") or task.get("import_tasks")


def dump(node):
    return json.dumps(node, sort_keys=True, default=str)


def strings(node):
    """Every string anywhere in a loaded YAML document, keys included."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for k, v in node.items():
            for s in strings(k):
                yield s
            for s in strings(v):
                yield s
    elif isinstance(node, list):
        for item in node:
            for s in strings(item):
                yield s


class ShapeTest(unittest.TestCase):
    def test_the_file_has_two_plays_with_the_expected_tags(self):
        plays = load()
        self.assertEqual(len(plays), 2)
        first = set()
        for _, (task, _b) in all_tasks([plays[0]]):
            first.update(task.get("tags") or [])
        self.assertTrue({"setup", "negative", "loaded"} <= first, "play 1 tags: %s" % sorted(first))
        second = set(plays[1].get("tags") or [])
        for _, (task, _b) in all_tasks([plays[1]]):
            second.update(task.get("tags") or [])
        self.assertIn("pilot", second)

    def test_the_plays_use_groups_not_host_names(self):
        plays = load()
        self.assertEqual([p["hosts"] for p in plays], ["target_stores", "podman_pilots"])
        for text in strings([p.get("tasks") for p in plays] + [p.get("vars") for p in plays]):
            self.assertNotIn("tgta-", text)
        # A host name in a comment is allowed to explain a run, but the usage line must say --limit.
        self.assertIn("--limit", raw_text())

    def test_the_shared_task_files_are_used(self):
        found = set()
        for _, (task, _b) in all_tasks():
            for target in (includes(task), imports(task)):
                if target:
                    found.add(os.path.basename(str(target)))
        self.assertIn("import_station_snapshot.yml", found)
        self.assertIn("pilot_bundle.yml", found)

    def test_the_header_defines_a_read_task(self):
        head = raw_text().split("- name:", 1)[0]
        self.assertIn("Read:", head)
        for tag in ("setup", "negative", "loaded", "pilot"):
            self.assertIn(tag, head)


class NoCredsTest(unittest.TestCase):
    def test_every_skopeo_command_has_no_creds(self):
        seen = 0
        for _, (task, _b) in all_tasks():
            cmd = module_of(task, COMMAND_MODULES)
            if cmd is None:
                continue
            text = dump(cmd)
            if "skopeo" in text:
                seen += 1
                self.assertIn("--no-creds", text, "%s: a skopeo call may use stored credentials" % task.get("name"))
        self.assertGreaterEqual(seen, 2, "the pilot play runs no skopeo, so this test checks nothing")

    def test_no_task_prints_a_password(self):
        for _, (task, _b) in all_tasks():
            debug = task.get("ansible.builtin.debug") or task.get("debug")
            texts = []
            if debug:
                texts.append(dump(debug))
            assert_ = task.get("ansible.builtin.assert") or task.get("assert")
            if assert_:
                texts += [str(assert_.get("fail_msg", "")), str(assert_.get("success_msg", ""))]
            for text in texts:
                for word in ("password", "auth"):
                    self.assertNotIn(word, text.lower(), "%s: prints or names %s" % (task.get("name"), word))

    def test_the_pilot_reads_the_record_anonymously_with_checked_tls(self):
        pilot = load()[1]
        found = 0
        for _, (task, _b) in all_tasks([pilot]):
            uri = module_of(task, URI_MODULES)
            if uri is None:
                continue
            found += 1
            self.assertTrue(uri.get("validate_certs") is True, task.get("name"))
            for key in ("url_username", "url_password", "force_basic_auth", "headers"):
                self.assertNotIn(key, uri, "%s sends a login (%s)" % (task.get("name"), key))
        self.assertGreaterEqual(found, 1)


class NothingTypedTest(unittest.TestCase):
    def test_no_digest_is_typed(self):
        self.assertIsNone(re.search(r"sha256:[0-9a-fA-F]{64}", raw_text()))

    def test_image_count_is_not_typed(self):
        pattern = re.compile(r"(?:\bimages|image_refs\s*\|\s*length)\s*(?:\|\s*int\s*)?(?:==|!=|>=|<=|>|<)\s*[0-9]")
        for text in strings(load()):
            self.assertIsNone(pattern.search(text), "a count is typed in: %s" % text[:120])
        # The count has to come from somewhere, or the check is empty.
        self.assertIn("image_count", raw_text())


class ReadsTest(unittest.TestCase):
    def test_reads_have_check_mode_false(self):
        reads = 0
        for _, (task, _b) in all_tasks():
            name = str(task.get("name", ""))
            if not name.startswith("Read:"):
                continue
            reads += 1
            self.assertIs(task.get("check_mode"), False, "%s needs check_mode: false" % name)
            if module_of(task, COMMAND_MODULES + URI_MODULES) is not None:
                self.assertIs(task.get("changed_when"), False, "%s needs changed_when: false" % name)
        self.assertGreaterEqual(reads, 5)

    def test_every_command_uri_or_shell_that_is_not_a_read_is_a_known_write(self):
        # A command that is not a Read: must be the wrapper run, so a new read is not left unnamed.
        allowed = ("ocp_load_wrapper_path",)
        for _, (task, _b) in all_tasks():
            if str(task.get("name", "")).startswith("Read:"):
                continue
            if module_of(task, COMMAND_MODULES + URI_MODULES) is None:
                continue
            self.assertTrue(any(a in dump(task) for a in allowed) or task.get("changed_when") is True,
                            "%s is a command or uri that is not named Read:" % task.get("name"))


class NegativeTest(unittest.TestCase):
    def negative_block(self):
        for _, (task, _b) in all_tasks():
            if "negative" in (task.get("tags") or []) and "block" in task:
                return task
        self.fail("no block is tagged negative")

    def test_negative_compares_the_stores_before_and_after(self):
        block = self.negative_block()
        keys = []
        compare = []
        for task, _b in walk(block["block"], False):
            target = includes(task)
            if target and "import_station_snapshot" in str(target):
                keys.append((task.get("vars") or {}).get("__snap_key"))
            text = dump(task)
            if not target and "negative-before" in text and "negative-after" in text:
                compare.append(text)
        self.assertEqual(len(keys), 2, "the negative check must include the snapshot task twice")
        self.assertEqual(len(set(keys)), 2, "the two snapshots share a key: %r" % keys)
        self.assertTrue(compare, "no task compares the two snapshots")
        self.assertTrue(any("==" in text for text in compare))
        for key in keys:
            self.assertIn(key, "".join(compare))

    def test_negative_folder_is_removed_in_always(self):
        block = self.negative_block()
        made = None
        removed = []
        for task, _b in walk(block["block"], False):
            file_ = module_of(task, ("ansible.builtin.file", "file"))
            if file_ and file_.get("state") == "directory":
                made = file_["path"]
        for task, _b in walk(block["block"], False):
            for part in task.get("always") or []:
                file_ = module_of(part, ("ansible.builtin.file", "file"))
                if file_ and file_.get("state") == "absent":
                    removed.append(file_["path"])
        self.assertIsNotNone(made, "the negative check makes no test folder")
        self.assertIn(made, removed)
        self.assertTrue(str(made).startswith("{{ __neg_dir") or str(made).startswith("/var/tmp/"))
        self.assertIn("/var/tmp/", raw_text())

    def test_negative_is_skipped_when_the_bundle_is_loaded(self):
        text = dump(self.negative_block())
        self.assertIn("ocp-loaded", text)
        self.assertIn("exists", text)

    def test_negative_runs_the_wrapper_with_a_source_folder_and_asserts_the_refusal(self):
        block = self.negative_block()
        runs = [t for t, _b in walk(block["block"], False)
                if module_of(t, COMMAND_MODULES) and "ocp_load_wrapper_path" in dump(module_of(t, COMMAND_MODULES))]
        self.assertEqual(len(runs), 1)
        self.assertIs(runs[0].get("failed_when"), False)
        self.assertIn("--source", dump(module_of(runs[0], COMMAND_MODULES)))
        text = dump(block)
        self.assertIn("OCP_HASH_MISMATCH", text)
        self.assertIn("refused", text)


class LocalhostTest(unittest.TestCase):
    def test_localhost_tasks_do_not_become(self):
        bad = []
        for _, (task, become) in all_tasks():
            if "block" in task:
                continue
            ocp_check = "ocp_check.py" in dump(task)
            if (task.get("delegate_to") == "localhost" or ocp_check) and become:
                bad.append(task.get("name"))
        self.assertEqual(bad, [])

    def test_ocp_check_is_run_with_the_documented_arguments(self):
        runs = [t for _, (t, _b) in all_tasks() if "block" not in t and "ocp_check.py" in dump(t)]
        self.assertEqual(len(runs), 1)
        argv = module_of(runs[0], COMMAND_MODULES)["argv"]
        self.assertEqual(argv[0], "python3")
        self.assertEqual(argv[1], "-I")
        self.assertIn("ocp_check.py", argv[2])
        self.assertEqual(argv[3], "cluster-files")
        # <folder> <registry> <images.txt> <pinned> <rebuilt>
        self.assertEqual(len(argv) - 4, 5)
        self.assertEqual(runs[0].get("delegate_to"), "localhost")
        self.assertIs(runs[0].get("become"), False)


if __name__ == "__main__":
    unittest.main()
