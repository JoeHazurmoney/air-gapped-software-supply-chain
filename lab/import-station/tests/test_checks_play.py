"""Text tests for the check plays (P1-F7-S2, #159): import_station_checks.yml and tasks/import_station_*.yml.

The plays run live, so a slip in them costs a trip to the lab. These tests read the YAML and pin two
slips that the first live run found.
"""
import glob
import os
import shutil
import tempfile
import unittest

import yaml

import make_test_bundle as mtb

HERE = os.path.dirname(os.path.abspath(__file__))
PLAYBOOKS = os.path.join(HERE, "..", "..", "playbooks")
CHECKS = os.path.join(PLAYBOOKS, "import_station_checks.yml")
TASK_FILES = sorted(glob.glob(os.path.join(PLAYBOOKS, "tasks", "import_station_*.yml")))


def load(path):
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def find_key(node, key):
    """Every value of `key` anywhere in a loaded YAML document."""
    found = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == key:
                found.append(v)
            found.extend(find_key(v, key))
    elif isinstance(node, list):
        for item in node:
            found.extend(find_key(item, key))
    return found


def walk(tasks, become):
    """Yield (task, effective become) for every task, blocks included.

    A task takes the nearest `become` set on itself or on a block around it. The F7-S2 files all run
    under a play with `become: true`, so that is the default.
    """
    for task in tasks or []:
        here = task.get("become", become)
        yield task, here
        for part in ("block", "rescue", "always"):
            if part in task:
                for pair in walk(task[part], here):
                    yield pair


def all_tasks():
    plays = load(CHECKS)
    for play in plays:
        top = play.get("become", False)
        for section in ("pre_tasks", "tasks", "post_tasks"):
            for pair in walk(play.get(section), top):
                yield CHECKS, pair
    for path in TASK_FILES:
        for pair in walk(load(path), True):
            yield path, pair


def includes(task):
    return task.get("ansible.builtin.include_tasks") or task.get("include_tasks")


class AlterIsBundleRelativeTest(unittest.TestCase):
    def test_every_alter_names_a_file_the_builder_makes(self):
        values = [v for v in find_key(load(CHECKS), "__run_alter") if v]
        self.assertTrue(values, "no check passes an --alter value, so this test checks nothing")
        for value in values:
            self.assertFalse(str(value).startswith(mtb.NAME), "%s starts with the bundle name" % value)
            self.assertNotIn("{{", str(value), "%s is a template, not a bundle-relative path" % value)
            dest = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, dest, True)
            root = mtb.build(dest, alter=value)
            self.assertTrue(os.path.isfile(os.path.join(root, *value.split("/"))), value)


class DigestsTagTest(unittest.TestCase):
    """The `digests` check (P2-F9-S1 L8) must make a media whose only catch is the sha384 list."""

    def digests_block(self):
        found = [t for _, (t, _b) in all_tasks() if t.get("tags") == ["digests"]]
        self.assertEqual(len(found), 1, "one task carries the digests tag")
        return found[0]

    def test_the_media_has_a_sha384_list_and_a_matching_sha256_list(self):
        inc = self.digests_block()["block"][0]
        self.assertEqual(inc["vars"]["__run_extra"], "sha384")
        self.assertIs(inc["vars"]["__run_hide"], True)
        self.assertEqual(inc["vars"]["__run_alter"], "raw/test-raw/x.txt")

    def test_the_run_file_passes_extra_and_hides_the_change(self):
        with open(os.path.join(PLAYBOOKS, "tasks", "import_station_run.yml"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("'--extra', __run_extra", text)
        self.assertIn("__run_hide", text)
        self.assertIn("m.sign(root)", text)

    def test_the_tag_runs_the_check_alone_and_all_runs_it_too(self):
        with open(CHECKS, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("__do_digests: \"{{ __all_tags or 'digests' in ansible_run_tags }}\"", text)


class NoBecomeForTheStoreTest(unittest.TestCase):
    """The tools container has no sudo, and a task that runs on localhost inherits the play's become."""

    def test_the_snapshot_file_is_included_by_the_run_file(self):
        names = [t for _, (t, _b) in all_tasks() if includes(t) and "import_station_snapshot" in str(includes(t))]
        self.assertTrue(names, "no task includes the snapshot file, so the checks below miss it")

    def test_every_localhost_task_runs_without_become(self):
        bad = []
        for path, (task, become) in all_tasks():
            if task.get("delegate_to") == "localhost" and become:
                bad.append("%s: %s" % (os.path.basename(path), task.get("name")))
        self.assertEqual(bad, [])

    def test_the_nexus_listing_runs_without_become(self):
        # e2e_nexus_list.yml delegates to localhost in the tasks it includes, so the includer must not become.
        bad = []
        seen = 0
        for path, (task, become) in all_tasks():
            target = includes(task)
            if target and "e2e_nexus_" in str(target):
                seen += 1
                if become:
                    bad.append("%s: %s" % (os.path.basename(path), task.get("name")))
        self.assertGreaterEqual(seen, 2, "the snapshot no longer lists both repositories")
        self.assertEqual(bad, [])


class NexusSearchPatternTest(unittest.TestCase):
    """Nexus refuses `q=*` with a 400: no leading wildcard, and three characters before a trailing one."""

    def test_no_search_pattern_is_a_bare_or_short_wildcard(self):
        values = []
        for path in [CHECKS] + TASK_FILES:
            values += find_key(load(path), "__nx_q")
        self.assertGreaterEqual(len(values), 2, "the snapshot passes no __nx_q, so this test checks nothing")
        for value in values:
            value = str(value)
            self.assertFalse(value.startswith("*"), "%r has a leading wildcard" % value)
            if value.endswith("*"):
                self.assertGreaterEqual(len(value.rstrip("*")), 3, "%r has under 3 characters before the *" % value)

    def test_the_snapshot_lists_the_whole_repository_with_an_empty_q(self):
        values = find_key(load(os.path.join(PLAYBOOKS, "tasks", "import_station_snapshot.yml")), "__nx_q")
        self.assertEqual(values, ["", ""])

    def test_the_page_task_leaves_out_q_when_it_is_empty(self):
        tasks = load(os.path.join(PLAYBOOKS, "tasks", "e2e_nexus_page.yml"))
        url = " ".join(find_key(tasks, "url")[0].split())
        self.assertIn("('&q=' ~ (__nx_q | urlencode)) if __nx_q else ''", url)
        self.assertNotIn("&q={{", url, "q is added whatever __nx_q holds")
        # The other callers keep the same URL: repository first, then q, then the token.
        self.assertLess(url.index("&q="), url.index("&continuationToken="))
        self.assertIn("repository={{ __nx_repo }}", url)


if __name__ == "__main__":
    unittest.main()
