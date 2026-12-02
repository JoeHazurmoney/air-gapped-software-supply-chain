"""Keep the transfer media (P1-F0-S5) the same in the PowerShell script, the inventory and the playbooks.

The media's hosts and size sit in lab/hyperv/TransferMedia.ps1 (the rules), in the inventory
(the guest steps) and in the playbook guards (the safety checks). A typo in one of them could
format the wrong disk, so these tests read all three.

Needs PyYAML, so run it in a job image (see lab/README.md), not on Windows.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

import yaml

from test_lab_hosts import load_inventory

ROOT = Path(__file__).resolve().parents[2]
TRANSFER_PS1 = ROOT / "lab" / "hyperv" / "TransferMedia.ps1"
GROUP_VARS = ROOT / "lab" / "inventory" / "group_vars" / "transfer_media.yml"
GUEST_PLAYBOOK = ROOT / "lab" / "playbooks" / "transfer_media_guest.yml"
HOSTS_PLAYBOOK = ROOT / "lab" / "playbooks" / "transfer_media_hosts.yml"
REFUSE_TASKS = ROOT / "lab" / "playbooks" / "tasks" / "transfer_media_refuse.yml"
MOUNT_TEMPLATE = ROOT / "lab" / "playbooks" / "templates" / "media-transfer.mount.j2"

GROUP = "transfer_media"
SLOT_TWO = "0:0:0:2"
STEPS = ("release", "arrive", "format")
ROW_RE = re.compile(r"'(?P<key>[\w-]+)'\s*=\s*'(?P<value>[\w-]+)'")


def group_vars() -> dict:
    return yaml.safe_load(GROUP_VARS.read_text(encoding="utf-8"))


def guest_blocks() -> dict[str, dict]:
    """The tag blocks of the guest playbook, by step name."""
    plays = yaml.safe_load(GUEST_PLAYBOOK.read_text(encoding="utf-8"))
    assert len(plays) == 1
    out = {}
    for task in plays[0]["tasks"]:
        for tag in task.get("tags", []):
            out[tag] = task
    return out


def ps_media_hosts() -> dict[str, str]:
    """The $MediaHosts row of TransferMedia.ps1: host name to enclave."""
    text = TRANSFER_PS1.read_text(encoding="utf-8")
    m = re.search(r"^\$MediaHosts\s*=\s*@\{(?P<rows>[^}]*)\}", text, re.MULTILINE)
    assert m, "no $MediaHosts table in TransferMedia.ps1"
    return {r["key"]: r["value"] for r in ROW_RE.finditer(m["rows"])}


def task_text(task: dict) -> str:
    return yaml.safe_dump(task)


def block_index(block: list[dict], name_re: str) -> int:
    """Position of the one task whose name matches."""
    hits = [i for i, t in enumerate(block) if re.search(name_re, t.get("name", ""))]
    assert len(hits) == 1, f"{name_re!r} matched {len(hits)} tasks"
    return hits[0]


class TransferMediaTest(unittest.TestCase):
    def test_media_hosts_match_the_ps_table(self):
        ps = ps_media_hosts()
        inv = {n: h for n, h in load_inventory().items() if GROUP in h["groups"]}
        self.assertEqual(set(ps), set(inv))
        for name, enclave in ps.items():
            # The enclave in the script is an inventory group of that host
            self.assertIn(enclave, inv[name]["groups"], name)
        self.assertEqual(set(group_vars()["transfer_media_roles"]), set(ps))

    def test_roles_follow_the_enclaves(self):
        roles = group_vars()["transfer_media_roles"]
        for name, enclave in ps_media_hosts().items():
            self.assertEqual(roles[name], "writer" if enclave == "vetting" else "reader", name)
        self.assertEqual(sorted(roles.values()), ["reader", "writer"])

    def test_the_media_matches_the_ps_table(self):
        gv = group_vars()
        text = TRANSFER_PS1.read_text(encoding="utf-8")
        row = re.search(rf"\$TransferMedia\s*=\s*@\{{\s*{gv['transfer_media_id']}\s*=\s*@\{{(?P<f>[^}}]*)\}}", text)
        self.assertIsNotNone(row, "no row for the media in $TransferMedia")
        self.assertIn(f"Label = '{gv['transfer_media_label']}'", row["f"])
        self.assertIn(f"MaxGB = {gv['transfer_media_size_gib']}", row["f"])
        # The label fits XFS's 12 characters
        self.assertLessEqual(len(gv["transfer_media_label"]), 12)

    def test_slot_two_is_free(self):
        for name, h in load_inventory().items():
            dd = h["data_disk"]
            if dd:
                self.assertFalse(dd["device"].endswith(SLOT_TWO), name)
        device = group_vars()["transfer_media_device"]
        self.assertTrue(device.endswith("-scsi-" + SLOT_TWO), device)
        # $MediaSlot in the script says location 2 as well
        self.assertRegex(TRANSFER_PS1.read_text(encoding="utf-8"), r"\$MediaSlot\s*=\s*@\{[^}]*ControllerLocation\s*=\s*2\b")

    def test_unit_name_matches_the_real_mount_path(self):
        # /media is a link to run/media (a tmpfs) on these guests, and systemd names a mount unit
        # from the real path. So the unit is run-media-transfer.mount, not media-transfer.mount.
        gv = group_vars()
        self.assertEqual(gv["transfer_media_where"], "/run/media/transfer")
        escaped = gv["transfer_media_where"].strip("/").replace("/", "-") + ".mount"
        self.assertEqual(gv["transfer_media_unit"], escaped)
        self.assertEqual(gv["transfer_media_unit"], "run-media-transfer.mount")
        # Consumers and container binds keep the path they were designed with
        self.assertEqual(gv["transfer_media_mount"], "/media/transfer")

    def test_the_real_path_is_used_where_systemd_looks(self):
        # Where=, the mkdir, the systemd-escape check, and every findmnt use the real path
        self.assertIn("Where={{ transfer_media_where }}", MOUNT_TEMPLATE.read_text(encoding="utf-8"))
        hosts = HOSTS_PLAYBOOK.read_text(encoding="utf-8")
        self.assertRegex(hosts, r'systemd-escape, -p, --suffix=mount, "\{\{ transfer_media_where \}\}"')
        self.assertRegex(hosts, r'mkdir, -p, "\{\{ transfer_media_where \}\}"')
        guest = GUEST_PLAYBOOK.read_text(encoding="utf-8")
        for m in re.finditer(r"findmnt[^\n]*", guest):
            self.assertNotIn("transfer_media_mount", m.group(0))
        self.assertNotIn("/media/transfer", guest)

    def test_mount_unit_options(self):
        text = MOUNT_TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("What=/dev/disk/by-label/{{ transfer_media_label }}", text)
        self.assertIn("Where={{ transfer_media_where }}", text)
        self.assertIn("nodev,nosuid,noexec", text)
        self.assertIn("context=system_u:object_r:container_file_t:s0", text)
        self.assertIn("{% if transfer_media_role == 'writer' %}rw{% else %}ro{% endif %}", text)
        # [Install] only for the writer: it is inside the writer's if-block
        self.assertEqual(text.count("[Install]"), 1)
        self.assertRegex(
            text,
            re.compile(r"\{% if transfer_media_role == 'writer' %\}(?:(?!\{%).)*\[Install\](?:(?!\{%).)*\{% endif %\}", re.S),
        )

    def test_mount_unit_renders_for_both_roles(self):
        try:
            import jinja2
        except ImportError:  # the job image may not carry it
            self.skipTest("jinja2 is not installed")
        tpl = jinja2.Template(MOUNT_TEMPLATE.read_text(encoding="utf-8"))
        gv = group_vars()
        common = {k: v for k, v in gv.items() if k.startswith("transfer_media_") and k not in ("transfer_media_role", "transfer_media_roles")}
        for host, role, rw in (("vet-git01", "writer", "rw"), ("tgta-import01", "reader", "ro")):
            out = tpl.render(ansible_managed="managed", inventory_hostname=host, transfer_media_role=role, **common)
            self.assertRegex(out, rf"(?m)^Options={rw},nodev,nosuid,noexec,context=\S+$", host)
            self.assertEqual("[Install]" in out, role == "writer", host)

    def test_every_guest_task_is_under_a_step_tag(self):
        plays = yaml.safe_load(GUEST_PLAYBOOK.read_text(encoding="utf-8"))
        self.assertEqual(plays[0]["hosts"], GROUP)
        self.assertIs(plays[0]["gather_facts"], False)
        self.assertIs(plays[0]["become"], True)
        for task in plays[0]["tasks"]:
            self.assertEqual(len(task.get("tags", [])), 1, task["name"])
            self.assertIn(task["tags"][0], STEPS)
        self.assertEqual(set(guest_blocks()), set(STEPS))

    def test_each_step_prints_a_result_and_refuses_through_the_shared_tasks(self):
        for step, task in guest_blocks().items():
            printed = [t for t in task["block"] if "MEDIA_RESULT" in task_text(t) and "ansible.builtin.debug" in t]
            self.assertEqual(len(printed), 1, step)
            self.assertIs(task["block"][-1], printed[0], step)
            rescue = task_text({"r": task["rescue"]})
            self.assertIn("tasks/transfer_media_refuse.yml", rescue, step)
            self.assertIn(f"__step: {step}", rescue, step)
        refuse = REFUSE_TASKS.read_text(encoding="utf-8")
        self.assertIn("MEDIA_RESULT", refuse)
        self.assertIn("ansible.builtin.fail", refuse)

    def test_refusal_messages_start_with_a_known_code(self):
        codes = set(group_vars()["transfer_media_error_codes"])
        self.assertEqual(
            codes, {"PARTIAL", "MANY_BUNDLES", "BUSY", "NOT_WRITER", "WRONG_DEVICE", "WRONG_SIZE", "NO_DEVICE", "WRONG_LABEL"}
        )
        used = set()
        for step, task in guest_blocks().items():
            for t in task["block"]:
                if "ansible.builtin.assert" in t:
                    msg = t["ansible.builtin.assert"]["fail_msg"]
                    code = msg.split(":")[0]
                    self.assertIn(code, codes, f"{step}: {t['name']}")
                    used.add(code)
        # Every code is raised somewhere
        self.assertEqual(used, codes)

    def test_format_is_writer_only(self):
        block = guest_blocks()["format"]["block"]
        role = block_index(block, r"Only the writer")
        sig = block_index(block, r"no signature")
        size = block_index(block, r"exactly the media size")
        wipe = block_index(block, r"Wipe old signatures")
        mkfs = block_index(block, r"Make the XFS drive")
        self.assertLess(max(role, sig, size), wipe)
        self.assertLess(wipe, mkfs)
        self.assertIn("transfer_media_role == 'writer'", task_text(block[role]))
        self.assertIn("__size_bytes", task_text(block[size]))
        # wipefs and mkfs run on the resolved device, which the size guard just checked
        for i in (wipe, mkfs):
            self.assertIn("__real.stdout", task_text(block[i]))
        # Nothing before the wipe changes the disk
        for t in block[:wipe]:
            self.assertNotIn("mkfs", task_text(t))
        # The role guard names its own code
        self.assertTrue(block[role]["ansible.builtin.assert"]["fail_msg"].startswith("NOT_WRITER:"))

    def test_format_refuses_a_mounted_disk(self):
        block = guest_blocks()["format"]["block"]
        busy = block_index(block, r"Nothing is using the disk")
        self.assertLess(busy, block_index(block, r"Wipe old signatures"))
        self.assertTrue(block[busy]["ansible.builtin.assert"]["fail_msg"].startswith("BUSY:"))

    def test_format_refuses_a_disk_with_any_signature(self):
        # blkid --probe sees filesystems and partition tables, so an OS or data disk is refused
        block = guest_blocks()["format"]["block"]
        probe = block_index(block, r"signature on the disk")
        sig = block_index(block, r"no signature")
        wipe = block_index(block, r"Wipe old signatures")
        self.assertLess(probe, sig)
        self.assertLess(sig, wipe)
        text = task_text(block[probe])
        self.assertIn("blkid", text)
        self.assertIn("--probe", text)
        self.assertIn("__real.stdout", text)
        check = block[sig]["ansible.builtin.assert"]
        self.assertIn("__probe.stdout", yaml.safe_dump(check["that"]))
        self.assertTrue(check["fail_msg"].startswith("WRONG_DEVICE:"))
        # The old constant guard is gone: it tested a string from the inventory, not the disk
        self.assertNotIn("slot-2 path", GUEST_PLAYBOOK.read_text(encoding="utf-8"))

    def test_release_checks_partial_before_unmount(self):
        block = guest_blocks()["release"]["block"]
        partial = block_index(block, r"No \.partial entry")
        refuse_partial = block_index(block, r"no half-written bundle")
        stop = block_index(block, r"^Stop the mount$")
        delete = block_index(block, r"Let the kernel drop the disk")
        sync = block_index(block, r"Write everything out")
        self.assertLess(partial, refuse_partial)
        self.assertLess(refuse_partial, sync)
        self.assertLess(sync, stop)
        self.assertLess(stop, delete)
        self.assertIn("*.partial", task_text(block[partial]))
        self.assertIn("/sys/block/", block[delete]["ansible.builtin.shell"])
        # The disk is deleted only after the check that nothing holds the mount
        self.assertLess(block_index(block, r"Nothing holds the media"), delete)
        # The manifest hash is read while the media is still mounted
        self.assertLess(block_index(block, r"Hash the bundle manifest"), stop)

    def test_release_guards_the_disk_before_it_deletes_it(self):
        block = guest_blocks()["release"]["block"]
        delete = block_index(block, r"Let the kernel drop the disk")
        for pattern in (r"The disk is there", r"plain sdX disk", r"exactly the media size", r"is the transfer media"):
            self.assertLess(block_index(block, pattern), delete, pattern)

    def test_hosts_playbook_sets_up_the_unit(self):
        plays = yaml.safe_load(HOSTS_PLAYBOOK.read_text(encoding="utf-8"))
        self.assertEqual(plays[0]["hosts"], GROUP)
        text = HOSTS_PLAYBOOK.read_text(encoding="utf-8")
        self.assertIn("media-transfer.mount.j2", text)
        # The unit is named for the real path; the playbook checks /media/transfer reaches it
        self.assertIn("transfer_media_where", text)
        self.assertIn("transfer_media_mount", text)
        self.assertIn("transfer_media_role == 'writer'", text)
        # Nothing in the setup touches the disk
        for word in ("mkfs", "wipefs"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
