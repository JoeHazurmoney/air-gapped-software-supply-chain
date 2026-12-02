"""Inventory and host check for the bootc pilot (P1-F8-S3, #175). Run through run-tests.sh helpers.

These read the real inventory files, so a typo in a path or a copied store variable shows up here.
"""
import glob
import json
import os
import re
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
LAB = os.path.join(HERE, "..", "..", "..")
INVENTORY = os.path.join(LAB, "inventory")
HOSTS = os.path.join(INVENTORY, "hosts.yml")
GROUP_VARS = os.path.join(INVENTORY, "group_vars")
HOST_VARS = os.path.join(INVENTORY, "host_vars")
HOST_CHECKS = os.path.join(LAB, "playbooks", "tasks", "host_checks.yml")
PLAYBOOKS = os.path.join(LAB, "playbooks")
PLAY = os.path.join(PLAYBOOKS, "pilot_bootc.yml")
CHECKS = os.path.join(PLAYBOOKS, "pilot_bootc_checks.yml")
TASKS = os.path.join(PLAYBOOKS, "tasks")
STEPS = ["prep", "switch", "post", "retarget", "upgrade", "rollback"]
CHECK_TAGS = ["prep", "switched", "vendor", "retargeted", "upgraded", "rolledback"]

# Words on a task that are not its module.
KEYWORDS = {
    "name", "when", "tags", "register", "vars", "changed_when", "failed_when", "check_mode",
    "delegate_to", "become", "run_once", "loop", "loop_control", "block", "rescue", "always",
    "environment", "no_log", "args", "ignore_errors", "until", "retries", "delay", "notify",
    "diff", "with_items", "any_errors_fatal", "throttle",
}
# Commands that only read. Each needs check_mode: false, so --check sees the real host (F6).
READ_COMMANDS = [
    r"bootc status", r"bootc upgrade --check", r"ostree admin config-diff", r"ostree ls",
    r"skopeo inspect", r"rpm -q", r"journalctl", r"sshd -T", r"sshd -t\b",
    r"systemctl is-enabled", r"systemctl is-active", r"firewall-cmd", r"(^|\s)date(\s|$)",
]
READ_MODULES = {"stat", "uri", "slurp"}


def _yaml(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _groups():
    """Every group under all.children, flattened by name."""
    found = {}

    def walk(children):
        for name, body in (children or {}).items():
            body = body or {}
            found[name] = body
            walk(body.get("children"))

    walk(_yaml(HOSTS)["all"]["children"])
    return found


def _group_vars(name):
    return _yaml(os.path.join(GROUP_VARS, name + ".yml"))


def _walk(items):
    """Every task in the list, in order, including those inside block, rescue and always."""
    for task in items or []:
        yield task
        for key in ("block", "rescue", "always"):
            if key in task:
                yield from _walk(task[key])


def _play_tasks():
    return _yaml(PLAY)[0]["tasks"]


def _task_file(name):
    return _yaml(os.path.join(TASKS, name))


def _bootc_files():
    """The play and every tasks/bootc_*.yml, as {path: top-level task list}."""
    found = {PLAY: _play_tasks()}
    for path in sorted(glob.glob(os.path.join(TASKS, "bootc_*.yml"))):
        found[path] = _yaml(path)
    return found


def _all_tasks():
    for tasks in _bootc_files().values():
        yield from _walk(tasks)


def _module(task):
    """The module key of a task, without the ansible.builtin. prefix."""
    for key in task:
        if key not in KEYWORDS:
            return key.rsplit(".", 1)[-1]
    return None


def _params(task):
    for key in task:
        if key not in KEYWORDS:
            return task[key]
    return None


def _cmdline(task):
    """The command text of a command or shell task, or "" for any other task."""
    if _module(task) not in ("command", "shell"):
        return ""
    params = _params(task)
    if isinstance(params, str):
        return params
    if params.get("argv") is not None:
        argv = params["argv"]
        return argv if isinstance(argv, str) else " ".join(str(a) for a in argv)
    return str(params.get("cmd", ""))


def _tags(task):
    tags = task.get("tags", [])
    return [tags] if isinstance(tags, str) else list(tags)


def _step(tag, tasks=None):
    """The tasks of one step, flattened in order. Each step is a top-level block with its tag."""
    found = []
    for item in _play_tasks() if tasks is None else tasks:
        if tag in _tags(item):
            found.extend(_walk([item]))
    return found


def _checks_tasks():
    return _yaml(CHECKS)[0]["tasks"]


def _checks_step(tag):
    return _step(tag, _checks_tasks())


def _text(value):
    return json.dumps(value, default=str)


def _imports(tasks, name):
    """The import_tasks of this file. The list may be flattened already, so each task counts once."""
    found = {}
    for task in _walk(tasks):
        if _module(task) == "import_tasks" and _params(task).endswith(name):
            found[id(task)] = task
    return list(found.values())


class InventoryGroups(unittest.TestCase):
    def test_bootc_pilots_group_holds_pilot02(self):
        self.assertEqual(list(_groups()["bootc_pilots"]["hosts"]), ["tgta-pilot02"])

    def test_pilot02_is_still_in_podman_pilots(self):
        self.assertIn("tgta-pilot02", _groups()["podman_pilots"]["hosts"])

    def test_store_vars_are_not_copied(self):
        # The host is always in podman_pilots, so that group owns the store address and the raw repo.
        bootc = _group_vars("bootc_pilots")
        podman = _group_vars("podman_pilots")
        for name in ("target_store_url", "pilot_raw_repo"):
            self.assertNotIn(name, bootc)
            self.assertIn(name, podman)


class BootcPilotVars(unittest.TestCase):
    def setUp(self):
        self.vars = _group_vars("bootc_pilots")

    def test_local_files_lists_the_five_paths(self):
        paths = self.vars["bootc_pilot_local_files"]
        self.assertEqual(len(paths), 5)
        for path, tail in zip(paths, ["ca.crt", "lab-ca.crt", "41-pilot-local.conf",
                                      "chrony.conf", "bootc-fetch-apply-updates.timer"]):
            self.assertTrue(path.endswith("/" + tail), path)

    def test_file_lists_use_real_paths(self):
        self.assertEqual(self.vars["bootc_pilot_required_files"],
                         ["/usr/bin/python3", "/usr/bin/sudo", "/usr/sbin/sshd"])
        self.assertEqual(self.vars["bootc_pilot_firewall_files"],
                         ["/usr/sbin/nft", "/usr/sbin/firewalld", "/usr/bin/firewall-cmd"])


class ExpectedImage(unittest.TestCase):
    def test_only_pilot02_sets_expected_image(self):
        owners = []
        for folder in (HOST_VARS, GROUP_VARS):
            for name in sorted(os.listdir(folder)):
                if name.endswith((".yml", ".yaml")):
                    data = _yaml(os.path.join(folder, name)) or {}
                    if "host_expected_image" in data:
                        owners.append(name)
        self.assertEqual(owners, ["tgta-pilot02.yml"])

    def test_pilot02_is_firewall_exempt(self):
        data = _yaml(os.path.join(HOST_VARS, "tgta-pilot02.yml"))
        self.assertIs(data["enclave_firewall_exempt"], True)

    def test_host_check_reads_expected_image(self):
        with open(HOST_CHECKS, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("host_expected_image | default(lab_registry ~ '/bootc/server:stable')", text)


class PlayShape(unittest.TestCase):
    def test_play_shape(self):
        plays = _yaml(PLAY)
        self.assertEqual(len(plays), 1)
        self.assertEqual(plays[0]["hosts"], "bootc_pilots")
        self.assertIs(plays[0]["become"], True)
        self.assertIs(plays[0]["gather_facts"], False)

    def test_every_step_has_a_tag(self):
        seen = set()
        for item in _play_tasks():
            tags = _tags(item)
            self.assertTrue(tags, "top-level task without a tag: %s" % item.get("name"))
            seen.update(tags)
        self.assertEqual(seen, set(STEPS) | {"always"})

    def test_every_step_starts_from_the_expect_helper(self):
        for tag in STEPS:
            self.assertTrue(_imports(_step(tag), "bootc_expect.yml"), tag)


def _check_reads(case, path, tasks):
    """Every read in the task list carries check_mode: false (F6). Returns how many reads it saw."""
    count = 0
    for task in _walk(tasks):
        line = _cmdline(task)
        is_cmd_read = any(re.search(p, line) for p in READ_COMMANDS)
        is_mod_read = _module(task) in READ_MODULES
        if not (is_cmd_read or is_mod_read):
            continue
        count += 1
        where = "%s: %s" % (os.path.basename(path), task.get("name"))
        case.assertIs(task.get("check_mode"), False, where)
        if is_cmd_read:
            case.assertIs(task.get("changed_when"), False, where)
    return count


class ReadsRule(unittest.TestCase):
    def test_reads_run_under_check(self):
        count = 0
        for path, tasks in _bootc_files().items():
            count += _check_reads(self, path, tasks)
        self.assertGreater(count, 15)

    def test_host_checks_bootc_read_runs_under_check(self):
        # R1: isolated.yml and acquire.yml include this file, and --check skips a read without the flag.
        reads = [t for t in _walk(_yaml(HOST_CHECKS)) if "bootc status" in _cmdline(t)]
        self.assertEqual(len(reads), 1)
        self.assertEqual(_check_reads(self, HOST_CHECKS, _yaml(HOST_CHECKS)), 1)

    def test_pair_file_is_read_only_and_always_runs(self):
        tasks = _task_file("bootc_pair.yml")
        for task in tasks:
            self.assertIs(task.get("check_mode"), False, task.get("name"))
            self.assertIn("always", _tags(task), task.get("name"))
        bundle = _imports(tasks, "pilot_bundle.yml")
        self.assertEqual(len(bundle), 1)
        self.assertEqual(_params(bundle[0]), "pilot_bundle.yml")

    def test_systemctl_is_enabled_tolerates_masked(self):
        found = 0
        for tasks in _bootc_files().values():
            flat = list(_walk(tasks))
            for i, task in enumerate(flat):
                if "systemctl is-enabled" not in _cmdline(task):
                    continue
                found += 1
                self.assertIs(task.get("failed_when"), False)
                self.assertEqual(_module(flat[i + 1]), "assert")
                self.assertIn(".stdout", _text(_params(flat[i + 1])["that"]))
        self.assertGreaterEqual(found, 1)


class Steps(unittest.TestCase):
    def test_staged_checks_import_skips_under_check(self):
        found = 0
        for tasks in _bootc_files().values():
            for task in _imports(tasks, "bootc_staged_checks.yml"):
                found += 1
                self.assertIn("not ansible_check_mode", _text(task.get("when")))
        self.assertGreaterEqual(found, 2)

    def test_update_ca_trust_reports_change_on_purpose(self):
        found = [t for t in _all_tasks() if "update-ca-trust" in _cmdline(t)]
        self.assertEqual(len(found), 1)
        self.assertIs(found[0].get("changed_when"), True)
        self.assertIn("not ansible_check_mode", _text(found[0].get("when")))

    def test_no_digest_in_playbooks_or_vars(self):
        # B2: digests come from the bundle. acquire_ocp_checks.yml pins one on purpose, so it is not scanned.
        paths = [PLAY, os.path.join(PLAYBOOKS, "pilot_bootc_checks.yml"),
                 os.path.join(GROUP_VARS, "bootc_pilots.yml"), os.path.join(HOST_VARS, "tgta-pilot02.yml")]
        paths += sorted(glob.glob(os.path.join(TASKS, "bootc_*.yml")))
        for path in paths:
            if not os.path.exists(path):
                continue
            with open(path, encoding="utf-8") as f:
                self.assertIsNone(re.search(r"sha256:[0-9a-f]{16,}", f.read()), path)

    def test_post_asserts_vendor_image_first(self):
        # F9: a test of position alone is not enough, so both tasks must exist.
        flat = _step("post")
        trust = [i for i, t in enumerate(flat) if "update-ca-trust" in _cmdline(t)]
        check = [i for i, t in enumerate(flat) if _module(t) == "assert"
                 and "bootc_pilot_registry" in _text(_params(t)["that"])
                 and "bootc_pilot_catalog" in _text(_params(t)["that"])]
        self.assertEqual(len(trust), 1)
        self.assertTrue(check)
        self.assertLess(check[0], trust[0])

    def test_timer_is_masked_never_enabled(self):
        masked = False
        for task in _all_tasks():
            if _module(task) != "systemd":
                continue
            params = _params(task)
            if "bootc-fetch-apply-updates.timer" not in str(params.get("name")):
                continue
            self.assertNotIn("enabled", params)
            masked = masked or params.get("masked") is True
        self.assertTrue(masked)

    def test_rollback_pass_is_exit_1(self):
        found = [t for t in _step("rollback") if "journalctl" in _cmdline(t) and "--since" in _cmdline(t)]
        self.assertEqual(len(found), 1)
        self.assertRegex(str(found[0]["failed_when"]), r"rc != 1")

    def test_no_pull_proof_uses_epoch_and_a_control(self):
        upgrade = _step("upgrade")
        self.assertTrue([t for t in upgrade if "date +%s" in _cmdline(t)])
        control = [t for t in upgrade if "journalctl --since @" in _cmdline(t)]
        self.assertTrue(control)
        for task in control:
            self.assertIn(" -g ", _cmdline(task))
            self.assertIn("bootc_pilot_no_pull_pattern", _cmdline(task))
            self.assertIn("bootc_pilot_pull_control", _text(task.get("when")))
        rollback = _step("rollback")
        self.assertTrue([t for t in rollback if "journalctl --since @" in _cmdline(t)])
        lines = [_cmdline(t) for t in rollback]
        boots = [i for i, line in enumerate(lines) if "journalctl --list-boots" in line]
        undo = [i for i, line in enumerate(lines) if "bootc rollback" in line]
        self.assertTrue(boots and undo)
        self.assertLess(boots[0], undo[0])
        for task in _all_tasks():
            self.assertNotIn("date -u", _cmdline(task))

    def test_pull_control_skips_when_the_image_is_in_the_rollback_slot(self):
        # R2: bootc stages an image it already holds with no pull, so the control can't pass there.
        flat = _step("upgrade")
        fact = [i for i, t in enumerate(flat) if _module(t) == "set_fact"
                and "__pull_expected" in _text(_params(t))]
        upgrade = [i for i, t in enumerate(flat) if _cmdline(t) == "bootc upgrade"]
        self.assertEqual(len(fact), 1)
        self.assertEqual(len(upgrade), 1)
        self.assertLess(fact[0], upgrade[0])
        # The fact reads the summary the precondition import just set, before a later import replaces it.
        expect = [i for i, t in enumerate(flat) if _module(t) == "import_tasks"
                  and _params(t).endswith("bootc_expect.yml")]
        self.assertLess(expect[0], fact[0])
        self.assertLess(fact[0], expect[1])
        expression = _params(flat[fact[0]])["__pull_expected"]
        self.assertIn("__summary.rollback_digest", expression)
        self.assertIn("__newer.digest", expression)
        self.assertIn("!=", expression)
        names = ("Find the pull in the journal", "The pull pattern matched the real pull")
        gated = [t for t in flat if t.get("name") in names]
        self.assertEqual(len(gated), 2)
        for task in gated:
            when = _text(task.get("when"))
            self.assertIn("__pull_expected | bool", when, task.get("name"))
            # The variable stays as a manual override.
            self.assertIn("bootc_pilot_pull_control | bool", when, task.get("name"))
        said = [t for t in flat if _module(t) == "debug" and "rollback slot" in _text(_params(t))]
        self.assertEqual(len(said), 1)
        self.assertIn("__pull_expected", _text(said[0].get("when")))

    def test_journal_proofs_read_only_bootcs_own_lines(self):
        # Ansible logs its own command line, pattern included, so an unscoped -g matches itself.
        found = [t for t in _all_tasks()
                 if "journalctl" in _cmdline(t) and "bootc_pilot_no_pull_pattern" in _cmdline(t)]
        self.assertEqual(len(found), 2)
        for task in found:
            argv = _params(task)["argv"]
            self.assertIn("-t", argv)
            at = argv.index("-t")
            self.assertEqual(argv[at + 1], "bootc")
            self.assertLess(at, argv.index("-g"))

    def test_no_pull_pattern_fits_the_real_journal(self):
        # Lines recorded on the pilot on 2026-11-30. journalctl -g is PCRE2 and this pattern has
        # capitals, so the match is case-sensitive. Python re is a fair proxy for the alternation.
        pattern = _yaml(os.path.join(GROUP_VARS, "bootc_pilots.yml"))["bootc_pilot_no_pull_pattern"]
        real = [
            "Pulling new image: ostree-unverified-registry:10.77.0.140:5000/almalinux-bootc-10.3:stable",
            "layers already present: 43; layers needed: 22 (339.7 MB)",
            "Successfully imported image: ostree-unverified-registry:10.77.0.140:5000/almalinux-bootc-10.3:stable",
        ]
        for line in real:
            self.assertTrue(re.search(pattern, "bootc[9867]: " + line), line)
        for line in ("ansible-ansible.legacy.command Invoked with argv=['bootc', 'upgrade']",
                     "bootc[1]: Starting syncfs for system repo"):
            self.assertFalse(re.search(pattern, line), line)

    def test_upgrade_check_names_the_real_text(self):
        found = [t for t in _all_tasks() if t.get("name") == "The newer image is on offer"]
        self.assertEqual(len(found), 1)
        that = _text(_params(found[0])["that"])
        self.assertIn("Update available for: docker://", that)
        self.assertIn("bootc_pilot_follow_ref", that)
        self.assertIn("Digest: ", that)
        self.assertIn("__newer.digest", that)
        self.assertIn("__upgrade_check.stdout", that)
        self.assertNotIn("__upgrade_check.stderr", that)
        self.assertIn("__upgrade_check.stderr", _text(_params(found[0])["fail_msg"]))

    def test_steps_use_the_expect_helper(self):
        for task in _walk(_play_tasks()):
            self.assertNotIn("bootc_status.py", _cmdline(task))
            self.assertNotIn("bootc status", _cmdline(task))
        lines = [_cmdline(t) for t in _walk(_task_file("bootc_expect.yml"))]
        self.assertEqual(len([x for x in lines if "bootc status --format=json" in x]), 1)
        self.assertEqual(len([x for x in lines if "bootc_status.py" in x and "check" in x]), 1)

    def test_local_files_come_from_the_variable(self):
        # Each literal path is written by exactly one prep task. Every other task reads the variable.
        for literal in ("41-pilot-local.conf", "lab-ca.crt", "/etc/chrony.conf"):
            owners = [(path, task) for path, tasks in _bootc_files().items()
                      for task in _walk(tasks) if literal in _text(task)
                      and not {"block", "rescue", "always"} & set(task)]
            self.assertEqual(len(owners), 1, literal)
            path, task = owners[0]
            self.assertEqual(path, PLAY, literal)
            self.assertIn(task, _step("prep"), literal)
        for path in _bootc_files():
            # The staged checks reach the list through bootc_prep_done.yml, which this loop does check.
            if path.endswith(("bootc_pair.yml", "bootc_firewall_fact.yml", "bootc_expect.yml",
                              "bootc_staged_checks.yml", "bootc_store_digest.yml")):
                continue
            with open(path, encoding="utf-8") as f:
                self.assertIn("bootc_pilot_local_files", f.read(), path)

    def test_staged_checks_read_the_commit(self):
        tasks = list(_walk(_task_file("bootc_staged_checks.yml")))
        with open(os.path.join(TASKS, "bootc_staged_checks.yml"), encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("staged-dir", text)
        self.assertNotIn("/ostree/deploy", text)
        reads = [t for t in tasks if "ostree ls --repo=/sysroot/ostree/repo" in _cmdline(t)]
        self.assertTrue(reads)
        for task in reads:
            self.assertIn("__staged_checksum", _cmdline(task))
        self.assertTrue([t for t in reads if "bootc_pilot_required_files" in _text(t)])
        for task in tasks:
            if "bootc_pilot_firewall_files" in _text(task):
                self.assertTrue("ostree ls" in _cmdline(task) or "__booted_fw" in _text(task.get("when"))
                                or "__staged_fw" in _text(task.get("when")), task.get("name"))

    def test_switch_allows_firewall_loss_upgrade_does_not(self):
        switch = _imports(_step("switch"), "bootc_staged_checks.yml")
        self.assertEqual(len(switch), 1)
        self.assertIn("enclave_firewall_exempt", str(switch[0]["vars"]["__fw_loss_allowed"]))
        upgrade = _imports(_step("upgrade"), "bootc_staged_checks.yml")
        self.assertEqual(len(upgrade), 1)
        self.assertIn(upgrade[0]["vars"]["__fw_loss_allowed"], (False, "false"))
        tasks = list(_walk(_task_file("bootc_staged_checks.yml")))
        fails = [t for t in tasks if _module(t) == "fail"]
        self.assertTrue([t for t in fails if "__fw_loss_allowed" in _text(t.get("when"))])
        text = _text(tasks)
        self.assertIn("firewall not carried to the vendor image (owner exemption, 2026-11-27)", text)
        self.assertIn("no firewalld on the pilot (owner exemption, 2026-11-27)", text)

    def test_nftables_guard_keys_on_nftables_alone(self):
        # I2: the vendor image has no firewalld, so the both-packages test never fires there.
        tasks = list(_walk(_task_file("bootc_staged_checks.yml")))
        reads = [t for t in tasks if _cmdline(t) == "rpm -q nftables"]
        self.assertEqual(len(reads), 1)
        self.assertIs(reads[0].get("check_mode"), False)
        self.assertIs(reads[0].get("changed_when"), False)
        facts = [t for t in tasks if _module(t) == "set_fact" and "__staged_nft" in _text(_params(t))]
        self.assertEqual(len(facts), 1)
        self.assertIn("/usr/sbin/nft", _text(_params(facts[0])))
        self.assertNotIn("firewalld", _text(_params(facts[0])))
        guards = [t for t in tasks if _module(t) == "fail" and "__booted_nft" in _text(t.get("when"))]
        self.assertEqual(len(guards), 1)
        when = _text(guards[0].get("when"))
        self.assertIn("__staged_nft", when)
        self.assertIn("__fw_loss_allowed", when)
        self.assertNotIn("__booted_fw", when)
        self.assertNotIn("__staged_fw", when)
        # The read comes before the guard, and the guard runs in the upgrade step with the loss off.
        self.assertLess(tasks.index(reads[0]), tasks.index(guards[0]))
        self.assertIn(_imports(_step("upgrade"), "bootc_staged_checks.yml")[0]["vars"]["__fw_loss_allowed"],
                      (False, "false"))

    def test_switch_proves_prep_before_it_stages(self):
        # I1: bootc switch rewrites spec.image at once, so a failed check after it blocks a re-run.
        flat = _step("switch")
        prep = [i for i, t in enumerate(flat)
                if _module(t) == "import_tasks" and _params(t).endswith("bootc_prep_done.yml")]
        switch = [i for i, t in enumerate(flat) if "bootc switch " in _cmdline(t)]
        self.assertEqual(len(prep), 1)
        self.assertEqual(len(switch), 1)
        self.assertLess(prep[0], switch[0])

    def test_rollback_precondition_names_the_rollback_slot(self):
        # bootc rollback boots whatever sits in the rollback slot, so it is checked before the reboot.
        first = _imports(_step("rollback"), "bootc_expect.yml")[0]["vars"]
        self.assertEqual(first["__x_booted"], "{{ __newer.digest }}")
        self.assertEqual(first["__x_rollback"], "{{ __older.digest }}")
        self.assertEqual(first["__x_staged"], "none")

    def test_switch_precondition_names_a_staged_leftover(self):
        first = _imports(_step("switch"), "bootc_expect.yml")[0]
        self.assertEqual(first["vars"]["__x_staged"], "none")
        self.assertIn("bootc/server:stable", first["vars"]["__x_spec"])

    def test_prep_checks_are_one_shared_file(self):
        # Staged checks and switch share the file, so neither keeps its own copy of the checks.
        self.assertTrue(_imports(_task_file("bootc_staged_checks.yml"), "bootc_prep_done.yml"))
        tasks = list(_walk(_task_file("bootc_prep_done.yml")))
        self.assertTrue([t for t in tasks if _module(t) == "stat"])
        self.assertTrue([t for t in tasks if "systemctl is-enabled" in _cmdline(t)])
        for task in _walk(_task_file("bootc_staged_checks.yml")):
            self.assertNotIn("bootc_pilot_local_files", _text(task))
            self.assertNotIn("is-enabled", _text(task))

    def test_firewall_fact_comes_from_the_host(self):
        tasks = list(_walk(_task_file("bootc_firewall_fact.yml")))
        self.assertTrue([t for t in tasks if "rpm -q" in _cmdline(t)])
        for folder in (GROUP_VARS, HOST_VARS):
            for name in os.listdir(folder):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    self.assertNotIn("booted_fw", f.read(), name)
        with open(os.path.join(INVENTORY, "hosts.yml"), encoding="utf-8") as f:
            self.assertNotIn("booted_fw", f.read())

    def test_retarget_uses_unshare(self):
        found = [_cmdline(t) for t in _step("retarget") if "unshare" in _cmdline(t)]
        self.assertEqual(len(found), 1)
        line = found[0]
        self.assertIn("unshare -m", line)
        self.assertIn("remount,rw /sysroot", line)
        self.assertLess(line.index("remount,rw /sysroot"), line.index("bootc switch --mutate-in-place"))


class ChecksPlay(unittest.TestCase):
    """The read-only checks playbook, one tag per step of the change playbook (Task 8)."""

    def test_checks_play_shape(self):
        plays = _yaml(CHECKS)
        self.assertEqual(len(plays), 1)
        self.assertEqual(plays[0]["hosts"], "bootc_pilots")
        self.assertIs(plays[0]["become"], True)
        self.assertIs(plays[0]["gather_facts"], False)

    def test_checks_has_every_tag(self):
        seen = set()
        for item in _checks_tasks():
            tags = _tags(item)
            self.assertTrue(tags, "top-level task without a tag: %s" % item.get("name"))
            seen.update(tags)
        self.assertEqual(seen, set(CHECK_TAGS) | {"always"})

    def test_checks_write_nothing(self):
        writers = {"copy", "template", "lineinfile", "blockinfile", "file", "systemd", "systemd_service",
                   "service", "reboot", "script", "raw"}
        for task in _walk(_checks_tasks()):
            self.assertNotIn(_module(task), writers, task.get("name"))
            line = _cmdline(task)
            self.assertIsNone(re.search(r"bootc (switch|rollback)|bootc upgrade(?!\s+--check)", line), line)
            for word in ("update-ca-trust", "unshare", "podman pull"):
                self.assertNotIn(word, line)

    def test_checks_reads_run_under_check(self):
        # Reuses the change playbook's rule. The shared task files are covered by the glob in that test.
        self.assertGreaterEqual(_check_reads(self, CHECKS, _checks_tasks()), 7)

    def test_checks_use_the_expect_helper(self):
        for task in _walk(_checks_tasks()):
            self.assertNotIn("bootc_status.py", _cmdline(task))
            self.assertNotIn("bootc status", _cmdline(task))
        for tag in ("switched", "retargeted", "upgraded", "rolledback"):
            self.assertTrue(_imports(_checks_step(tag), "bootc_expect.yml"), tag)
            self.assertTrue(_imports(_checks_step(tag), "bootc_store_digest.yml"), tag)
        for tag in ("prep", "vendor"):
            self.assertFalse(_imports(_checks_step(tag), "bootc_expect.yml"), tag)

    def test_checks_expect_the_right_slots(self):
        def first(tag):
            return _imports(_checks_step(tag), "bootc_expect.yml")[0]["vars"]
        self.assertEqual(first("switched")["__x_booted"], "{{ __older.digest }}")
        retargeted = first("retargeted")
        self.assertEqual(retargeted["__x_spec"], "{{ bootc_pilot_follow_ref }}")
        self.assertEqual(retargeted["__x_booted"], "{{ __older.digest }}")
        self.assertEqual(retargeted["__x_staged"], "none")
        upgraded = first("upgraded")
        self.assertEqual(upgraded["__x_spec"], "{{ bootc_pilot_follow_ref }}")
        self.assertEqual(upgraded["__x_booted"], "{{ __newer.digest }}")
        self.assertEqual(upgraded["__x_rollback"], "{{ __older.digest }}")
        rolledback = first("rolledback")
        self.assertEqual(rolledback["__x_booted"], "{{ __older.digest }}")
        self.assertEqual(rolledback["__x_rollback"], "{{ __newer.digest }}")

    def test_store_digest_file_reads_the_tag_without_creds(self):
        tasks = list(_walk(_task_file("bootc_store_digest.yml")))
        reads = [t for t in tasks if "skopeo inspect --no-creds --format" in _cmdline(t)]
        self.assertEqual(len(reads), 1)
        self.assertIn("__x_tag", _cmdline(reads[0]))
        self.assertTrue([t for t in tasks if _module(t) == "assert" and "__x_digest" in _text(t)])

    def test_checks_loop_over_local_files(self):
        prep = _checks_step("prep")
        # The existence loop and the masked timer live in the shared file. Prep does not type them again.
        self.assertEqual(len(_imports(prep, "bootc_prep_done.yml")), 1)
        shared = list(_walk(_task_file("bootc_prep_done.yml")))
        self.assertTrue([t for t in shared if "bootc_pilot_local_files" in _text(t.get("loop"))])
        diff = [t for t in prep if "ostree admin config-diff" in _cmdline(t)]
        self.assertEqual(len(diff), 1)
        asserts = [t for t in prep if _module(t) == "assert" and "bootc_pilot_local_files" in _text(t.get("loop"))]
        self.assertTrue(asserts)
        with open(CHECKS, encoding="utf-8") as f:
            text = f.read()
        for literal in ("ca.crt", "lab-ca.crt", "41-pilot-local.conf", "chrony.conf", "certs.d",
                        "bootc-fetch-apply-updates"):
            self.assertNotIn(literal, text)

    def test_skopeo_certs_proof_is_in_switched(self):
        proof = [t for t in _checks_step("switched") if "skopeo inspect --no-creds" in _cmdline(t)
                 and "bootc_pilot_follow_ref" in _cmdline(t)]
        self.assertEqual(len(proof), 1)
        for task in _checks_step("prep"):
            self.assertNotIn("skopeo", _text(task))
        self.assertFalse(_imports(_checks_step("prep"), "bootc_store_digest.yml"))

    def test_checks_firewall_is_conditional(self):
        vendor = _checks_step("vendor")
        self.assertTrue(_imports(vendor, "bootc_firewall_fact.yml"))
        gated = 0
        for task in vendor:
            names_zone = "get-active-zones" in _cmdline(task)
            asserts_sc = _module(task) == "assert" and "sc-" in _text(_params(task))
            if names_zone or asserts_sc:
                gated += 1
                self.assertIn("__booted_fw", _text(task.get("when")), task.get("name"))
        self.assertGreaterEqual(gated, 3)
        self.assertIn("no firewalld on the pilot (owner exemption, 2026-11-27)", _text(vendor))
        exempt = [t for t in vendor if _module(t) == "debug" and "owner exemption" in _text(t)]
        self.assertTrue(exempt)
        self.assertIn("not (__booted_fw | bool)", _text(exempt[0].get("when")))
        # N2: the unit is read whether or not firewalld is there, and only recorded.
        record = [t for t in vendor if "systemctl is-active sc-enclave-nft.service" in _cmdline(t)]
        self.assertEqual(len(record), 1)
        self.assertIs(record[0].get("failed_when"), False)
        self.assertNotIn("__booted_fw", _text(record[0].get("when")))
        shown = [t for t in vendor if _module(t) == "debug" and "sc-enclave-nft.service" in _text(t)
                 and "__booted_fw" not in _text(t.get("when"))]
        self.assertTrue(shown)

    def test_checks_vendor_proves_system_trust_and_hardening(self):
        vendor = _checks_step("vendor")
        fetch = [t for t in vendor if _module(t) == "uri" and "resolved.yaml" in _text(_params(t))]
        self.assertEqual(len(fetch), 1)
        self.assertIs(_params(fetch[0])["validate_certs"], True)
        self.assertNotIn("ca_path", _params(fetch[0]))
        self.assertTrue(_imports(vendor, "bootc_prep_done.yml"))
        self.assertTrue([t for t in vendor if "sshd -T" in _cmdline(t)])
        self.assertIn("passwordauthentication no", _text(vendor))
        self.assertIn("chronyd", _text(vendor))

    def test_checks_end_with_the_summary_record(self):
        last = _checks_tasks()[-1]
        self.assertEqual(_module(last), "debug")
        self.assertIn("always", _tags(last))
        self.assertIn("__summary", _text(last))


if __name__ == "__main__":
    unittest.main()
