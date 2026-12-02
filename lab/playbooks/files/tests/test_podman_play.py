"""Shape of pilot_podman_checks.yml (P1-F8-S2). Run through run-tests.sh helpers.

The reads before the pull block must run under --check, or the dry run has no bundle to show.
The refused pull must not fail the task itself, because the assert reads its error.
"""
import os
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
PLAYBOOK = os.path.join(HERE, "..", "..", "pilot_podman_checks.yml")


def _load():
    with open(PLAYBOOK, encoding="utf-8") as f:
        plays = yaml.safe_load(f)
    assert len(plays) == 1
    return plays[0], plays[0]["tasks"]


def _block(tasks):
    blocks = [t for t in tasks if "block" in t]
    assert len(blocks) == 1
    return blocks[0]


class PodmanPlayShape(unittest.TestCase):
    def test_play_targets_the_group_as_root(self):
        play, _ = _load()
        self.assertEqual(play["hosts"], "podman_pilots")
        self.assertIs(play["become"], True)
        self.assertIs(play["gather_facts"], False)

    def test_reads_before_the_pull_block_run_under_check(self):
        _, tasks = _load()
        before = [t for t in tasks if "block" not in t and "ansible.builtin.debug" not in t]
        self.assertGreaterEqual(len(before), 6)
        for t in before:
            self.assertIs(t.get("check_mode"), False, t["name"])

    def test_every_top_level_task_carries_the_pull_tag(self):
        _, tasks = _load()
        for t in tasks:
            self.assertIn("pull", t.get("tags", []), t["name"])

    def test_pull_block_is_skipped_under_check(self):
        _, tasks = _load()
        self.assertEqual(_block(tasks)["when"], "not ansible_check_mode")

    def test_pull_block_cleans_up_in_always(self):
        _, tasks = _load()
        always = _block(tasks)["always"]
        self.assertEqual(len(always), 1)
        argv = always[0]["ansible.builtin.command"]["argv"]
        self.assertEqual(argv[:3], ["podman", "rmi", "--ignore"])

    def test_absent_pull_does_not_fail_the_task(self):
        _, tasks = _load()
        pulls = []
        for t in _block(tasks)["block"]:
            argv = t.get("ansible.builtin.command", {}).get("argv", [])
            if argv[:2] == ["podman", "pull"] and "__absent" in argv[2]:
                pulls.append(t)
        self.assertEqual(len(pulls), 1)
        self.assertIs(pulls[0]["failed_when"], False)


if __name__ == "__main__":
    unittest.main()
