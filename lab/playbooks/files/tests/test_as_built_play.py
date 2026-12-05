"""Shape of as_built.yml, import_idle.yml and their task files (PC-F1-S2, #187). Run through run-tests.sh helpers.

The capture must only read, must never save a secret, and must never touch a denied file. These tests
list every module the files may use and what each may do, so a later edit that adds a write, a POST,
a shell or a missing no_log is caught here and not on the live lab. The INDEX.tsv template is
rendered here too, because Ansible only shows a template mistake on a live run.
"""
import json
import os
import re
import sys
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
PLAYS = os.path.join(HERE, "..", "..", "as_built.yml")
IDLE_PLAY = os.path.join(HERE, "..", "..", "import_idle.yml")
TASKS = os.path.join(HERE, "..", "..", "tasks")
HOST = os.path.join(TASKS, "as_built_host.yml")
NEXUS = os.path.join(TASKS, "as_built_nexus.yml")
IDLE = os.path.join(TASKS, "import_idle.yml")
FILES = os.path.join(HERE, "..", "as_built_files.yml")
sys.path.insert(0, os.path.join(HERE, ".."))

import as_built_redact  # noqa: E402

OUT = "{{ as_built_out }}"
NEWLINE = chr(10)
NEW_TASK_FILES = ("tasks/as_built_host.yml", "tasks/as_built_nexus.yml", "tasks/import_idle.yml")
HELPER = re.compile(r"^\{\{ ?playbook_dir ?\}\}/files/as_built_(redact|norm|versions)\.py$")
# Each entry is the start of an argv. `ss -H...` is checked on its own, because the flags vary.
COMMANDS = (
    ("cat", "/etc/os-release"), ("cat", "/proc/meminfo"), ("df", "-B1"), ("podman", "ps"),
    ("podman", "container", "inspect"), ("podman", "stats", "--no-stream"), ("bootc", "status", "--json"),
    ("rpm", "-qa"), ("systemctl", "list-unit-files"), ("nft", "-s", "list", "table"), ("lslocks",),
    ("id", "-u"), ("python3", "-I"), ("ansible", "--version"),
)


def _load(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _plays():
    return _load(PLAYS)


def _leaves(tasks):
    """Every task that is not a block, walking block, rescue and always."""
    for t in tasks:
        if "block" in t:
            for part in ("block", "rescue", "always"):
                for x in _leaves(t.get(part, [])):
                    yield x
        else:
            yield t


def _module(task):
    mods = [k for k in task if k.startswith("ansible.builtin.")]
    return (mods[0].split(".")[-1], task[mods[0]]) if mods else (None, None)


def _split(text):
    """Split on spaces, but keep a Jinja expression whole: {{ a }} becomes {{a}}."""
    text = re.sub(r"\{\{(.*?)\}\}", lambda m: "{{" + m.group(1).replace(" ", "") + "}}", text)
    return text.split()


def _words(args):
    if isinstance(args, str):
        return _split(args)
    if "argv" in args:
        return [str(w) for w in args["argv"]]
    return _split(str(args.get("cmd", "")))


def _strip_runuser(words):
    """Drop a leading `runuser -u <user> -- env XDG_RUNTIME_DIR=<dir>`."""
    if (len(words) > 6 and words[0] == "runuser" and words[1] == "-u" and words[3] == "--"
            and words[4] == "env" and words[5].startswith("XDG_RUNTIME_DIR=")):
        return words[6:]
    return words


def _command_ok(words):
    w = _strip_runuser(words)
    if len(w) > 1 and w[0] == "ss" and w[1].startswith("-H"):
        return True
    return any(tuple(w[:len(c)]) == c for c in COMMANDS)


class Item(object):
    def __init__(self, src, play, task):
        self.src, self.play, self.task = src, play, task

    @property
    def local(self):
        t = self.task
        if t.get("delegate_to") == "localhost":
            return True
        if self.src == "as_built.yml":
            return self.play["hosts"] == "localhost"
        return self.src == "as_built_nexus.yml"  # included only from a play on localhost

    @property
    def label(self):
        return "%s: %s" % (self.src, self.task.get("name"))


def _items():
    out = []
    for i, play in enumerate(_plays()):
        for t in _leaves(play["tasks"]):
            out.append(Item("as_built.yml", play, t))
    for path in (HOST, NEXUS, IDLE):
        for t in _leaves(_load(path)):
            out.append(Item(os.path.basename(path), None, t))
    for t in _leaves(_load(IDLE_PLAY)[0]["tasks"]):
        out.append(Item("import_idle.yml", _load(IDLE_PLAY)[0], t))
    return out


def violations(item):
    """Why a task is not read-only, as a list of sentences. Empty when it is allowed."""
    task = item.task
    name, args = _module(task)
    label = item.label
    if name is None:
        return ["%s: no ansible.builtin module" % label]
    bad = []
    if name == "command":
        w = _words(args)
        if not _command_ok(w):
            bad.append("%s: command %r is not on the list" % (label, " ".join(w[:4])))
        w = _strip_runuser(w)
        if w[:2] == ["python3", "-I"] and not (len(w) > 2 and HELPER.match(w[2])):
            bad.append("%s: python3 -I may only run an as_built helper" % label)
    elif name == "uri":
        if str(args.get("method", "GET")).upper() != "GET":
            bad.append("%s: uri may only GET" % label)
        if "body" in args or "body_format" in args:
            bad.append("%s: uri may not send a body" % label)
    elif name in ("find", "slurp", "stat", "set_fact", "assert", "debug", "fail"):
        pass
    elif name == "include_vars":
        target = args if isinstance(args, str) else args.get("file", "")
        if not str(target).endswith("files/as_built_files.yml"):
            bad.append("%s: include_vars of %r is not allowed" % (label, target))
    elif name in ("include_tasks", "import_tasks"):
        target = args if isinstance(args, str) else args.get("file", "")
        if not str(target).endswith(NEW_TASK_FILES):
            bad.append("%s: %s of %r is not allowed" % (label, name, target))
    elif name == "copy":
        if not str(args.get("dest", "")).startswith(OUT):
            bad.append("%s: copy may only write under as_built_out" % label)
        if args.get("remote_src"):
            bad.append("%s: copy may not use remote_src" % label)
        if not item.local:
            bad.append("%s: copy must run on localhost" % label)
    elif name == "file":
        if args.get("state") not in ("directory", "absent"):
            bad.append("%s: file state %r is not allowed" % (label, args.get("state")))
        if not str(args.get("path", "")).startswith(OUT):
            bad.append("%s: file may only touch as_built_out" % label)
        if not item.local:
            bad.append("%s: file must run on localhost" % label)
    else:
        bad.append("%s: module %s is not allowed" % (label, name))
    if item.local and item.src != "as_built.yml" and task.get("delegate_to") == "localhost" \
            and task.get("become") is not False:
        bad.append("%s: a delegated task must have become: false" % label)
    return bad


def _blob(task):
    return json.dumps(task, default=str)


def _includes(task):
    name, args = _module(task)
    if name not in ("include_tasks", "import_tasks"):
        return ""
    return str(args if isinstance(args, str) else args.get("file", ""))


class PlayShape(unittest.TestCase):
    def test_play_order_and_hosts(self):
        hosts = [p["hosts"] for p in _plays()]
        self.assertEqual(len(hosts), 7)
        self.assertEqual([hosts[i] for i in (0, 1, 3, 4, 5, 6)],
                         ["localhost", "tgta-import01", "localhost", "localhost", "tgta-import01", "localhost"])
        self.assertIn("as_built_hosts", hosts[2])
        self.assertIn("supply_chain:pxe_servers", hosts[2])

    def test_every_play_reads_in_check_mode_and_makes_no_facts_call(self):
        for p in _plays() + _load(IDLE_PLAY):
            self.assertIs(p.get("check_mode"), False, p["name"])
            self.assertIs(p.get("gather_facts"), False, p["name"])

    def test_the_local_plays_use_the_lab_ca_and_check_certificates(self):
        plays = _plays()
        for i in (0, 3, 4):
            uri = plays[i]["module_defaults"]["ansible.builtin.uri"]
            self.assertEqual(uri["ca_path"], "{{ lab_secrets_dir }}/lab-ca.crt")
            self.assertIs(uri["validate_certs"], True)
        text = json.dumps([plays, _load(NEXUS)]).lower()
        self.assertNotIn('"validate_certs": false', text)

    def test_host_plays_become_root_and_local_plays_do_not(self):
        for i, p in enumerate(_plays()):
            self.assertIs(p.get("become", False), i in (1, 2, 5), "play %d" % i)
            if p["hosts"] == "localhost":
                self.assertEqual(p.get("connection"), "local")

    def test_the_other_plays_get_the_output_folder_from_localhost(self):
        for i, p in enumerate(_plays()[1:], 1):
            self.assertEqual(p["vars"]["as_built_out"], "{{ hostvars['localhost'].as_built_out }}", "play %d" % i)

    def test_the_task_files_are_included_where_they_belong(self):
        plays = _plays()

        def incl(i):
            return [_includes(t) for t in _leaves(plays[i]["tasks"])]
        self.assertTrue(any(x.endswith("tasks/import_idle.yml") for x in incl(1)))
        self.assertTrue(any(x.endswith("tasks/as_built_host.yml") for x in incl(2)))
        self.assertTrue(any(x.endswith("tasks/as_built_nexus.yml") for x in incl(3)))
        self.assertTrue(any(x.endswith("tasks/import_idle.yml") for x in incl(5)))
        idle = _load(IDLE_PLAY)
        self.assertEqual([p["hosts"] for p in idle], ["target_stores"])
        self.assertIs(idle[0]["become"], True)
        self.assertTrue(any(_includes(t).endswith("tasks/import_idle.yml") for t in _leaves(idle[0]["tasks"])))

    def test_vars_files_only_load_the_files_list(self):
        for p in _plays():
            for v in p.get("vars_files", []):
                self.assertEqual(v, "files/as_built_files.yml")
        self.assertIn("files/as_built_files.yml", _plays()[2]["vars_files"])


class Report(unittest.TestCase):
    """The last play's summary of files that were not saved. It once said "none" by mistake."""

    def _tasks(self):
        return list(_leaves(_plays()[-1]["tasks"]))

    def test_no_lookup_globs_a_folder_in_the_middle_of_a_path(self):
        # fileglob expands only the file name. A "*" in a folder name made it warn and skip the loop,
        # so three real "missing" lines in INDEX.tsv never reached the summary (found live, 2026-12-04).
        for t in self._tasks():
            text = json.dumps(t, default=str)
            if "fileglob" in text:
                self.assertNotRegex(text, r"/\*/", t.get("name"))

    def test_the_summary_loops_over_what_find_returned(self):
        tasks = self._tasks()
        finds = [t for t in tasks if _module(t)[0] == "find"
                 and _module(t)[1].get("patterns") == "INDEX.tsv"]
        self.assertEqual(len(finds), 1)
        args = _module(finds[0])[1]
        self.assertEqual(args["paths"], OUT + "/hosts")
        self.assertIs(args["recurse"], True)
        reg = finds[0]["register"]
        adds = [t for t in tasks if t.get("name") == "Report | Add the INDEX.tsv lines that are not saved"]
        self.assertEqual(len(adds), 1)
        self.assertIn(reg + ".files", adds[0]["loop"])
        self.assertLess(tasks.index(finds[0]), tasks.index(adds[0]))


class ReadOnly(unittest.TestCase):
    def test_play_is_read_only(self):
        items = _items()
        self.assertGreater(len(items), 60)
        for item in items:
            self.assertEqual(violations(item), [], item.label)

    def test_the_rule_engine_catches_a_write(self):
        # Without these, a broken rule could pass every real task by saying nothing.
        def bad(module, args, src="as_built.yml", **more):
            task = {"name": "x", "ansible.builtin." + module: args}
            task.update(more)
            return violations(Item(src, {"hosts": "localhost"}, task))
        self.assertTrue(bad("command", {"argv": ["rm", "-rf", "/"]}))
        self.assertTrue(bad("command", {"argv": ["podman", "rm", "nexus"]}))
        self.assertTrue(bad("command", {"argv": ["python3", "-c", "print(1)"]}))
        self.assertTrue(bad("command", {"argv": ["python3", "-I", "/tmp/x.py"]}))
        self.assertTrue(bad("command", {"cmd": "runuser -u x -- env XDG_RUNTIME_DIR=/r podman rm y"}))
        self.assertEqual(bad("command", {"cmd": "runuser -u {{ u }} -- env XDG_RUNTIME_DIR=/r podman ps"}), [])
        self.assertEqual(bad("command", {"argv": ["ss", "-Htlnup"]}), [])
        self.assertTrue(bad("command", {"argv": ["ss", "-K"]}))
        self.assertTrue(bad("shell", "echo hi > /etc/x"))
        self.assertTrue(bad("raw", "echo hi"))
        self.assertTrue(bad("uri", {"url": "https://x", "method": "POST"}))
        self.assertTrue(bad("uri", {"url": "https://x", "body": "{}"}))
        self.assertEqual(bad("uri", {"url": "https://x", "method": "GET"}), [])
        self.assertTrue(bad("copy", {"dest": "/etc/x", "content": "x"}))
        # A copy in a host task file that is not sent to localhost would write on the lab host.
        self.assertTrue(bad("copy", {"dest": OUT + "/a", "content": "x"}, src="as_built_host.yml"))
        self.assertEqual(bad("copy", {"dest": OUT + "/a", "content": "x"}, src="as_built_host.yml",
                             delegate_to="localhost", become=False), [])
        self.assertTrue(bad("copy", {"dest": OUT + "/a", "content": "x"}, src="as_built_host.yml",
                            delegate_to="localhost"))  # a delegated task must set become: false
        self.assertTrue(bad("file", {"path": "/etc", "state": "absent"}))
        self.assertTrue(bad("file", {"path": OUT + "/a", "state": "touch"}))
        self.assertTrue(bad("include_tasks", "tasks/other.yml"))
        self.assertTrue(bad("include_vars", "vars/other.yml"))
        self.assertTrue(bad("package", {"name": "x"}))
        self.assertTrue(bad("service", {"name": "x", "state": "stopped"}))
        self.assertEqual(bad("file", {"path": OUT + "/a", "state": "directory"}), [])

    def test_uri_get_only(self):
        seen = 0
        for item in _items():
            name, args = _module(item.task)
            if name == "uri":
                seen += 1
                self.assertIn(str(args.get("method", "GET")).upper(), ("GET",), item.label)
                self.assertNotIn("body", args, item.label)
                self.assertNotIn("body_format", args, item.label)
        self.assertGreaterEqual(seen, 5)

    def test_no_shell_or_flock(self):
        for item in _items():
            for key in item.task:
                self.assertNotIn(key.split(".")[-1], ("shell", "raw", "script"), item.label)
        for path in (PLAYS, IDLE_PLAY, HOST, NEXUS, IDLE):
            data = json.dumps(_load(path)).lower()
            self.assertNotIn("flock", data, path)

    def test_python_only_on_localhost(self):
        seen = 0
        for item in _items():
            name, args = _module(item.task)
            if name == "command" and _strip_runuser(_words(args))[:2] == ["python3", "-I"]:
                seen += 1
                self.assertTrue(item.local, item.label)
        self.assertGreaterEqual(seen, 8)

    def test_every_read_task_skips_check_mode_and_is_not_a_change(self):
        for item in _items():
            name, _ = _module(item.task)
            if name in ("command", "uri", "find", "slurp", "stat"):
                self.assertIs(item.task.get("check_mode"), False, item.label)
            if name in ("command", "uri"):
                self.assertIs(item.task.get("changed_when"), False, item.label)

    def test_every_assert_names_what_failed(self):
        count = 0
        for item in _items():
            if _module(item.task)[0] == "assert":
                count += 1
                self.assertTrue(_module(item.task)[1].get("fail_msg"), item.label)
        self.assertGreaterEqual(count, 4)


class Secrets(unittest.TestCase):
    PASSWORD = re.compile(r"nexus_admin_password(?!_file)|gitlab_api_token|url_password")

    def test_secret_tasks_are_no_log(self):
        holders = 0
        for item in _items():
            name, args = _module(item.task)
            text = _blob(item.task)
            secret = name == "slurp" or bool(self.PASSWORD.search(text))
            if name == "command" and "as_built_redact.py" in text and "--path" in text:
                secret = True
            if name == "command" and self._carries_container_env(args):
                secret = True
            if secret:
                holders += 1
                self.assertIs(item.task.get("no_log"), True, item.label)
        # Nexus (2 reads), the registry reads, slurp, the redactor, and the 4 inspect and containers tasks
        self.assertGreaterEqual(holders, 10)

    @staticmethod
    def _carries_container_env(args):
        """podman inspect prints each container's Config.Env, and the containers sort reads that output."""
        words = _words(args)
        return "inspect" in words or (len(words) > 3 and words[2].endswith("as_built_norm.py")
                                      and words[3] == "containers")

    def test_the_container_tasks_are_found_by_the_no_log_rule(self):
        # Without this, a rule that matched nothing would pass every real task.
        self.assertTrue(self._carries_container_env({"cmd": "podman container inspect a b"}))
        self.assertTrue(self._carries_container_env(
            {"cmd": "runuser -u u -- env XDG_RUNTIME_DIR=/r podman container inspect a"}))
        self.assertTrue(self._carries_container_env(
            {"argv": ["python3", "-I", "{{ playbook_dir }}/files/as_built_norm.py", "containers", "-"]}))
        self.assertFalse(self._carries_container_env(
            {"argv": ["python3", "-I", "{{ playbook_dir }}/files/as_built_norm.py", "ports", "-"]}))
        found = [i for i in _items() if i.task.get("no_log") and _module(i.task)[0] == "command"
                 and self._carries_container_env(_module(i.task)[1])]
        self.assertEqual(len(found), 4)  # root inspect, root sort, rootless inspect, rootless sort

    def test_no_secret_in_url(self):
        for item in _items():
            name, args = _module(item.task)
            if name == "uri":
                url = str(args["url"]).lower()
                for bad in ("password", "token", "url_password", "@"):
                    self.assertNotIn(bad, url, item.label)

    def test_password_file_stat_before_use(self):
        tasks = list(_leaves(_load(NEXUS)))
        self._stat_then_assert_before_uri(tasks, "nexus_admin_password_file")
        play = _plays()[4]
        self._stat_then_assert_before_uri(list(_leaves(play["tasks"])), "registry-password")

    def _stat_then_assert_before_uri(self, tasks, needle):
        mods = [_module(t)[0] for t in tasks]
        stat = [i for i, t in enumerate(tasks) if mods[i] == "stat" and needle in _blob(t)]
        self.assertTrue(stat, needle)
        self.assertEqual(mods[stat[0] + 1], "assert", needle)
        self.assertLess(stat[0], mods.index("uri"), needle)

    def test_no_raw_secret_shapes_in_the_files(self):
        for path in (PLAYS, IDLE_PLAY, HOST, NEXUS, IDLE, FILES):
            with open(path, encoding="utf-8") as f:
                text = f.read()
            self.assertNotRegex(text, r"glpat-[A-Za-z0-9_-]{10,}", path)
            self.assertNotRegex(text, r"-----BEGIN [A-Z ]*PRIVATE KEY", path)


class EmptyArguments(unittest.TestCase):
    """ansible-core 2.22 can turn a templated argument that renders empty into None, and the module then
    fails. A stdin that can be empty (a zero-byte file, a host with no files) needs a guard.
    The guard here is to end it with `~ __nl`, so it always holds at least a newline. Every helper strips it."""

    GUARDED = re.compile(r"^\{\{.* ~ __nl ?\}\}$")

    @classmethod
    def unguarded(cls, task):
        name, args = _module(task)
        if name != "command" or not isinstance(args, dict) or "stdin" not in args:
            return None
        value = str(args["stdin"])
        if "{{" not in value or cls.GUARDED.match(value):
            return None  # a plain text value is never empty, or it is guarded
        return value

    def test_stdin_never_renders_empty(self):
        seen = 0
        for item in _items():
            args = _module(item.task)[1]
            if isinstance(args, dict) and "stdin" in args:
                seen += 1
                self.assertIsNone(self.unguarded(item.task), item.label)
        self.assertGreaterEqual(seen, 9)

    def test_the_stdin_rule_catches_an_unguarded_value(self):
        def task(stdin):
            return {"ansible.builtin.command": {"argv": ["x"], "stdin": stdin}}
        self.assertTrue(self.unguarded(task("{{ item.content }}")))
        self.assertTrue(self.unguarded(task("{{ __ss.stdout | default('') }}")))
        self.assertTrue(self.unguarded(task("{{ __all_found | join(__nl) }}")))
        self.assertIsNone(self.unguarded(task("{{ item.content ~ __nl }}")))
        self.assertIsNone(self.unguarded(task("{{ (__all_found | join(__nl)) ~ __nl }}")))

    def test_the_guard_is_never_empty_when_rendered(self):
        try:
            import jinja2
        except ImportError:
            self.skipTest("jinja2 is not installed")
        env = jinja2.Environment(trim_blocks=True)
        for stdin in ("{{ item.content ~ __nl }}", "{{ (__all_found | join(__nl)) ~ __nl }}"):
            out = env.from_string(stdin).render(item={"content": ""}, __all_found=[], __nl=NEWLINE)
            self.assertEqual(out, NEWLINE)


class Window(unittest.TestCase):
    def test_window_check_first(self):
        first = _plays()[0]["tasks"][0]
        name, args = _module(first)
        self.assertEqual(name, "assert")
        that = json.dumps(args["that"])
        self.assertIn("0125", that)
        self.assertIn("0234", that)
        self.assertIn("now(utc=true, fmt='%H%M')", json.dumps(first))
        self.assertTrue(args.get("fail_msg"))

    def test_idle_check_before_and_after(self):
        plays = _plays()
        saves = {}
        for i in (1, 5):
            inc = [t for t in _leaves(plays[i]["tasks"]) if _includes(t).endswith("tasks/import_idle.yml")]
            self.assertEqual(len(inc), 1, "play %d" % i)
            saves[i] = inc[0]["vars"]["__idle_save"]
        self.assertEqual(saves[1], "measured/tgta-import01/idle-before.txt")
        self.assertEqual(saves[5], "measured/tgta-import01/idle-after.txt")
        words = [tuple(_words(_module(t)[1])[:2]) for t in _leaves(_load(IDLE)) if _module(t)[0] == "command"]
        self.assertIn(("lslocks", "--noheadings"), words)
        self.assertIn(("podman", "ps"), words)

    def test_the_idle_check_has_no_save_in_the_standalone_play(self):
        inc = [t for t in _leaves(_load(IDLE_PLAY)[0]["tasks"]) if _includes(t).endswith("tasks/import_idle.yml")]
        self.assertEqual(inc[0]["vars"]["__idle_save"], "")


class DenyList(unittest.TestCase):
    def test_deny_list_matches_redactor(self):
        deny = _load(FILES)["as_built_deny"]
        bases = set()
        for pattern in as_built_redact.DENY:
            if pattern.startswith("*/"):
                rest = pattern[2:]
            else:
                rest = pattern
            if "/" not in rest:
                bases.add(rest)  # a pattern with a folder in it is for denied() alone
        self.assertEqual(set(deny), bases)
        self.assertFalse([d for d in deny if d.endswith(".pub")])  # denied() holds the exception
        # Not vacuous: the folder rules stay out of find's list, since find would never match them.
        self.assertFalse([d for d in deny if "/" in d])
        self.assertGreaterEqual(len(deny), 10)

    def test_find_excludes_deny_list(self):
        seen = 0
        for item in _items():
            name, args = _module(item.task)
            # A find on localhost under as_built_out reads our own record, not a lab host's files.
            if name == "find" and not (item.local and str(args["paths"]).startswith(OUT)):
                seen += 1
                self.assertEqual(args["excludes"], "{{ as_built_deny }}", item.label)
                self.assertIn("as_built_max_bytes", str(args["size"]), item.label)
        self.assertGreaterEqual(seen, 3)

    def test_redactor_codes_handled(self):
        seen = 0
        for item in _items():
            name, args = _module(item.task)
            if name == "command" and "--path" in _words(args):
                seen += 1
                m = re.search(r"rc not in \[([0-9, ]+)\]", str(item.task["failed_when"]))
                self.assertTrue(m, item.label)
                self.assertEqual([int(x) for x in m.group(1).split(",")], [0, 3, 4])
        self.assertEqual(seen, 1)

    def test_filter_paths_before_slurp(self):
        tasks = list(_leaves(_load(HOST)))
        flt = [i for i, t in enumerate(tasks) if "--filter-paths" in _words(_module(t)[1] or "")]
        slurp = [i for i, t in enumerate(tasks) if _module(t)[0] == "slurp"]
        self.assertEqual(len(flt), 1)
        self.assertEqual(len(slurp), 1)
        self.assertLess(flt[0], slurp[0])
        # The slurp reads what survived the filter, the size limit and the Windows check, and nothing else.
        self.assertEqual(_module(tasks[slurp[0]])[1]["src"], "{{ item }}")
        self.assertEqual(tasks[slurp[0]]["loop"], "{{ __fetch }}")

    def test_redactor_stdin_no_newline(self):
        tasks = list(_leaves(_load(HOST)))
        redact = [t for t in tasks if "--path" in _words(_module(t)[1] or "")]
        self.assertEqual(len(redact), 1)
        args = _module(redact[0])[1]
        self.assertIs(args["stdin_add_newline"], False)
        self.assertIn("--b64", args["argv"])
        save = [t for t in tasks if _module(t)[0] == "copy" and str(_module(t)[1].get("content", "")).startswith(
            "{{ item.stdout }}")]
        self.assertEqual(len(save), 1)
        self.assertTrue(_module(save[0])[1]["content"].endswith("\n"))
        self.assertEqual(_module(save[0])[1]["content"], "{{ item.stdout }}\n")

    def test_aggregate_after_hosts(self):
        plays = _plays()
        host_calls = [" ".join(_words(_module(t)[1])) for t in _leaves(_load(HOST))
                      if _module(t)[0] == "command"]
        self.assertTrue([c for c in host_calls if " containers " in c])
        self.assertTrue([c for c in host_calls if " bootc " in c])
        self.assertFalse([c for c in host_calls if " aggregate " in c])
        agg = [(i, j) for i, p in enumerate(plays) for j, t in enumerate(_leaves(p["tasks"]))
               if _module(t)[0] == "command" and "aggregate" in _words(_module(t)[1])]
        self.assertEqual(len(agg), 1)
        self.assertEqual(agg[0], (3, 0))
        self.assertTrue(any(_includes(t).endswith("tasks/as_built_host.yml") for t in _leaves(plays[2]["tasks"])))
        # The nexus include comes after the aggregate task.
        nexus = [j for j, t in enumerate(_leaves(plays[3]["tasks"])) if _includes(t).endswith("as_built_nexus.yml")]
        self.assertTrue(nexus and nexus[0] > 0)


class FilesList(unittest.TestCase):
    def test_vars(self):
        data = _load(FILES)
        self.assertEqual(data["as_built_max_bytes"], 1048576)
        files = data["as_built_files"]
        self.assertEqual(set(files), {"all", "gitlab_servers", "acquire", "nexus_servers", "target_stores",
                                      "pxe_servers", "package_mode"})
        paths = []
        for group, entries in files.items():
            for e in entries:
                self.assertTrue(e["patterns"] and isinstance(e["recurse"], bool), (group, e))
                paths.append(e["path"])
                if "dirs" in e:
                    self.assertIn("sub", e)
        # Spot checks against the probe: the folders the ledger names.
        self.assertIn("/etc/containers/systemd", paths)
        self.assertIn("/etc/gitlab-runner", paths)
        self.assertIn("/home/gitlab-runner/runner", paths)
        self.assertIn("/var/lib/gitlab/config", paths)
        self.assertTrue([e for e in files["gitlab_servers"] if e.get("dirs") == "gitlab-runner*"])
        self.assertTrue([e for e in files["all"] if e["path"] == "/etc/systemd/system" and e["recurse"]])

    def test_no_pattern_asks_for_a_denied_file(self):
        for group, entries in _load(FILES)["as_built_files"].items():
            for e in entries:
                for pattern in e["patterns"]:
                    sample = "/x/" + pattern.replace("*", "a")
                    self.assertFalse(as_built_redact.denied(sample), (group, e["path"], pattern))


class IndexTemplate(unittest.TestCase):
    """Render the INDEX.tsv template with plain Jinja, as Ansible does (trim_blocks on)."""

    @classmethod
    def setUpClass(cls):
        try:
            import jinja2
        except ImportError:
            raise unittest.SkipTest("jinja2 is not installed")
        cls.jinja2 = jinja2
        cls.tasks = list(_leaves(_load(HOST)))

    def _template(self, key):
        for t in self.tasks:
            args = _module(t)[1]
            if _module(t)[0] == "set_fact" and key in args:
                return args[key]
        self.fail("no set_fact of %s" % key)

    def _render(self, **ctx):
        env = self.jinja2.Environment(trim_blocks=True, keep_trailing_newline=True)
        env.filters["regex_findall"] = lambda s, p: re.findall(p, s)
        ctx["__tab"] = "\t"
        return env.from_string(self._template("__index_text")).render(**ctx)

    def test_every_status(self):
        found = [{"item": {"label": "/a"}, "files": [{"path": "/a/ok"}, {"path": "/a/bad"}]},
                 {"item": {"label": "/gone"}, "files": []},
                 {"item": {"label": "/big"}, "files": []},
                 {"item": {"label": "/both"}, "files": []}]
        big = [{"files": []}, {"files": []}, {"files": [{"path": "/big/huge"}]}, {"files": []}]
        redacted = [{"item": {"source": "/a/ok"}, "rc": 0, "stderr": "redactions=3\n"},
                    {"item": {"source": "/a/bin"}, "rc": 4, "stderr": ""}]
        text = self._render(
            __all_found=["/a/bad", "/a/ok", "/a/bin", "/big/huge", "/x/y\\x2dz", "/p/denied"],
            __allowed=["/a/bad", "/a/ok", "/a/bin", "/big/huge", "/x/y\\x2dz"],
            __big=["/big/huge"], __unsafe=["/x/y\\x2dz"],
            __found={"results": found}, __found_big={"results": big}, __redacted={"results": redacted})
        lines = sorted(x for x in text.splitlines() if x)
        self.assertEqual(lines, sorted([
            "/a/ok\tsaved\t3", "/a/bin\trefused:content\t0", "/big/huge\ttoo-big\t0",
            "/x/y\\x2dz\trefused:path\t0", "/p/denied\trefused:denied\t0",
            "/gone\tmissing\t0", "/both\tmissing\t0"]))

    def test_the_windows_check_lists_the_characters_a_name_cannot_hold(self):
        chars = None
        for t in self.tasks:
            args = _module(t)[1]
            if _module(t)[0] == "set_fact" and "__bad_chars" in args:
                chars = args["__bad_chars"]
        self.assertTrue(chars)
        for c in ("\\", ":", "<", ">", '"', "|", "?", "*"):
            self.assertIn(c, chars)
        self.assertNotIn("/", chars)


if __name__ == "__main__":
    unittest.main()
