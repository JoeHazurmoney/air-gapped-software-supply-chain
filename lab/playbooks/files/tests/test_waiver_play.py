"""Static check of the W1 play in vetting_checks.yml (P1-F1-S9).

The play's first task is delegated to localhost. With interpreter_python = auto_silent, Ansible then
used the control node's /usr/local/bin/python3.14 on vet-git01, where it doesn't exist. The first
live W1 run failed on that: `podman image exists` came back without a result and the cleanup task
died. So the block that runs on vet-git01 must pin the host's python3.

The helper image has no PyYAML, so this reads the file as text, by indentation.

Run: cd lab/playbooks/files/tests && python -m unittest -v
"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLAYBOOK = os.path.join(HERE, "..", "..", "vetting_checks.yml")
BLOCK_NAME = "- name: Waiver | The two runs on vet-git01"


def _lines():
    with open(PLAYBOOK, encoding="utf-8") as f:
        return f.read().splitlines()


def _waiver_play():
    lines = _lines()
    start = [i for i, ln in enumerate(lines) if ln.startswith("- name: The scan waiver path works")]
    assert len(start) == 1, "expected exactly one W1 play"
    end = next((i for i in range(start[0] + 1, len(lines)) if lines[i].startswith("- name:")), len(lines))
    return lines[start[0]:end]


def _block_task(play):
    """The lines of the task that starts at BLOCK_NAME, up to the next task at the same indent."""
    idx = [i for i, ln in enumerate(play) if ln.strip() == BLOCK_NAME and ln.startswith("    - name:")]
    assert len(idx) == 1, "expected exactly one vet-git01 block"
    end = next((i for i in range(idx[0] + 1, len(play)) if play[i].startswith("    - name:")), len(play))
    return play[idx[0]:end]


class WaiverPlayInterpreter(unittest.TestCase):
    def test_the_guard_task_is_delegated_to_localhost(self):
        # If this stops being true, the pin below may no longer be needed. Revisit it then.
        play = _waiver_play()
        first = next(i for i, ln in enumerate(play) if ln.startswith("  tasks:")) + 1
        end = next((i for i in range(first + 1, len(play)) if play[i].startswith("    - name:")), len(play))
        self.assertTrue(any(ln.strip() == "delegate_to: localhost" for ln in play[first:end]))

    def test_the_vet_git01_block_pins_the_host_python(self):
        task = _block_task(_waiver_play())
        header = task[:next(i for i, ln in enumerate(task) if ln.startswith("      block:"))]
        text = "\n".join(header)
        self.assertRegex(text, r"(?m)^      vars:\n        ansible_python_interpreter: /usr/bin/python3$")

    def test_the_cleanup_is_inside_the_block(self):
        # The cleanup runs in the block's always section, so it gets the same pin.
        task = _block_task(_waiver_play())
        always = [i for i, ln in enumerate(task) if ln.startswith("      always:")]
        self.assertEqual(len(always), 1)
        self.assertTrue(any("Remove the temp folder" in ln for ln in task[always[0]:]))

    def test_the_temp_folder_is_on_the_disk(self):
        # The stager needs SCAN_TEMP_RESERVE (5 GiB) free beside each file. vet-git01's /tmp is a
        # 3.3 GB tmpfs, so the first live case died on NO_SPACE. The folder must go on /var/tmp.
        task = _block_task(_waiver_play())
        i = next(n for n, ln in enumerate(task) if ln.strip() == "- name: Waiver | A temp folder")
        body = chr(10).join(task[i:i + 6])
        self.assertIn("ansible.builtin.tempfile:", body)
        self.assertRegex(body, r"(?m)^\s+path: /var/tmp$")

    def test_no_localhost_task_in_the_block(self):
        # A delegated task inside the block would inherit the pin and break on the control node.
        task = _block_task(_waiver_play())
        self.assertFalse(any(re.match(r"\s+delegate_to:\s*localhost", ln) for ln in task))


if __name__ == "__main__":
    unittest.main()
