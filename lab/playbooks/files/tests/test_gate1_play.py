"""Shape of gate1_trace.yml and tasks/gate1_fetch.yml (P1-F8-S4, #183). Run through run-tests.sh helpers.

The walk must only read. These tests list every module the files may use and what each may do, so a
later edit that adds a write, a POST or a lock is caught here and not on the live lab. They also keep
the playbook and trace_chain.py in step: the facts the helper reads must be facts the playbook saves.
"""
import json
import os
import re
import sys
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
PLAYBOOK = os.path.join(HERE, "..", "..", "gate1_trace.yml")
FETCH = os.path.join(HERE, "..", "..", "tasks", "gate1_fetch.yml")
LAYOUT = os.path.join(HERE, "fixtures", "gate1", "layout.json")
sys.path.insert(0, os.path.join(HERE, ".."))

import trace_chain as tc  # noqa: E402

LOCAL_OUT = ("{{ __out }}", "{{ gate1_out }}", "{{ trace_out")
TEMP = "{{ __tmp.path }}"
READ_ONLY_MODULES = ("tempfile", "slurp", "stat", "set_fact", "assert", "debug", "fail")
ALLOWED_FETCH_INCLUDES = ("gate1_fetch.yml", "import_station_snapshot.yml")
SKOPEO = re.compile(r"^set -o pipefail; skopeo inspect --raw --no-creds "
                    r"\{\{ \('docker://' ~ __[a-z_]+\) \| quote \}\} \| sha256sum$")
RPM_MODES = ("-q", "-qf", "-qp", "-V", "-Kv")
FIND_WRITES = ("-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprintf", "-fls")


def _load(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _plays():
    return _load(PLAYBOOK)


def _fetch_tasks():
    return _load(FETCH)


def _leaves(tasks, in_always=False):
    """Every task that is not a block, with whether it sits in an always: section."""
    for t in tasks:
        if "block" in t:
            for x in _leaves(t["block"], in_always):
                yield x
            for x in _leaves(t.get("rescue", []), in_always):
                yield x
            for x in _leaves(t.get("always", []), True):
                yield x
        else:
            yield t, in_always


def _module(task):
    mods = [k for k in task if k.startswith("ansible.builtin.")]
    return (mods[0].split(".")[-1], task[mods[0]]) if mods else (None, None)


def _split(text):
    """Split on spaces, but keep a Jinja expression such as {{ __script }} whole, written as {{__script}}."""
    text = re.sub(r"\{\{(.*?)\}\}", lambda m: "{{" + m.group(1).replace(" ", "") + "}}", text)
    return text.split()


def _words(args):
    """The words of a command task: argv as given, or cmd split on spaces."""
    if isinstance(args, str):
        return _split(args)
    if "argv" in args:
        return [str(w) for w in args["argv"]]
    return _split(str(args.get("cmd", "")))


def _under(path, prefixes):
    return isinstance(path, str) and path.startswith(prefixes)


def violations(task, in_always, includes, host_play=False):
    """Why a task is not read-only, as a list of sentences. Empty when it is allowed.

    host_play is true in a play that runs on the hosts: there a copy or file must be delegated to localhost,
    because the facts folder is on the controller. The one exception is removing the temp folder, in always:.
    """
    name, args = _module(task)
    label = task.get("name", "?")
    bad = []
    if name is None:
        return ["%s: no ansible.builtin module" % label]
    if name == "command":
        w = _words(args)
        first = w[0] if w else ""
        ok = {"sha256sum", "rpm", "find", "cat", "journalctl", "lslocks", "date"}
        two = {"dnf": "repoquery", "podman": "ps", "bootc": "status", "python3": "-I"}
        if first in two:
            if len(w) < 2 or w[1] != two[first]:
                bad.append("%s: %s may only run %s" % (label, first, two[first]))
        elif first not in ok:
            bad.append("%s: command %r is not on the list" % (label, first))
        if first == "dnf" and not {"--cacheonly", "-C"} & set(w):
            bad.append("%s: dnf must carry --cacheonly" % label)
        if first == "dnf" and not [x for x in w if x.startswith("--setopt=logdir=" + TEMP)]:
            bad.append("%s: dnf must carry --setopt=logdir= under the temp folder" % label)
        if first == "find" and set(w) & set(FIND_WRITES):
            bad.append("%s: find may not write" % label)
        if first == "journalctl" and [x for x in w if re.match(r"^--(rotate|vacuum|flush|sync|setup-keys)", x)]:
            bad.append("%s: journalctl may only read" % label)
        if first == "python3" and not (len(w) > 3 and w[1] == "-I" and w[2] == "{{__script}}"):
            bad.append("%s: python3 -I may only run trace_chain.py" % label)
    elif name == "shell":
        cmd = args.get("cmd") if isinstance(args, dict) else None
        if not isinstance(cmd, str) or not SKOPEO.match(cmd) or args.get("executable") != "/bin/bash":
            bad.append("%s: shell may only run the skopeo inspect pipeline under bash, not %r" % (label, args))
    elif name == "uri":
        if str(args.get("method", "GET")).upper() != "GET":
            bad.append("%s: uri may only GET" % label)
        if "body" in args or "body_format" in args:
            bad.append("%s: uri may not send a body" % label)
    elif name == "get_url":
        if not _under(args.get("dest"), TEMP):
            bad.append("%s: get_url may only write under the temp folder" % label)
    elif name == "copy":
        if not _under(args.get("dest"), LOCAL_OUT):
            bad.append("%s: copy may only write under trace_out" % label)
        if args.get("remote_src"):
            bad.append("%s: copy may not use remote_src" % label)
    elif name == "file":
        state = args.get("state")
        if state == "absent":
            if not (in_always and _under(args.get("path"), TEMP)):
                bad.append("%s: file state=absent only removes the temp folder, in always:" % label)
        elif state == "directory":
            if not _under(args.get("path"), LOCAL_OUT):
                bad.append("%s: file may only make folders under trace_out" % label)
        else:
            bad.append("%s: file state %r is not allowed" % (label, state))
    elif name == "tempfile":
        if args.get("state") != "directory":
            bad.append("%s: tempfile makes a folder only" % label)
    elif name in ("include_tasks", "import_tasks"):
        target = args if isinstance(args, str) else args.get("file", "")
        if not str(target).endswith(includes):
            bad.append("%s: %s of %r is not allowed" % (label, name, target))
    elif name not in READ_ONLY_MODULES:
        bad.append("%s: module %s is not allowed" % (label, name))
    if host_play and name in ("copy", "file"):
        removal = name == "file" and args.get("state") == "absent" and in_always
        if not removal and task.get("delegate_to") != "localhost":
            bad.append("%s: a %s in a host play must have delegate_to: localhost" % (label, name))
        if task.get("delegate_to") == "localhost" and task.get("become") is not False:
            bad.append("%s: a delegated %s must have become: false" % (label, name))
    return bad


def _all_leaves():
    """(play name or 'fetch', task, in_always, includes) for both files."""
    out = []
    for i, play in enumerate(_plays()):
        for t, a in _leaves(play["tasks"]):
            out.append(("play %d" % i, t, a, ALLOWED_FETCH_INCLUDES))
    for t, a in _leaves(_fetch_tasks()):
        out.append(("fetch", t, a, ALLOWED_FETCH_INCLUDES))
    return out


class PlayShape(unittest.TestCase):
    def test_play_order_and_hosts(self):
        hosts = [p["hosts"] for p in _plays()]
        self.assertEqual(hosts, ["localhost", "tgta-import01", "tgta-pilot01:tgta-pilot02", "localhost",
                                 "tgta-pilot01:tgta-pilot02", "localhost"])

    def test_every_play_reads_in_check_mode_and_makes_no_facts_call(self):
        for p in _plays():
            self.assertIs(p.get("check_mode"), False, p["name"])
            self.assertIs(p.get("gather_facts"), False, p["name"])

    def test_the_local_plays_use_the_lab_ca_and_check_certificates(self):
        plays = _plays()
        for i in (0, 3, 5):
            uri = plays[i]["module_defaults"]["ansible.builtin.uri"]
            self.assertEqual(uri["ca_path"], "{{ __ca }}")
            self.assertIs(uri["validate_certs"], True)
            self.assertEqual(plays[i]["vars"]["__ca"], "{{ lab_secrets_dir }}/lab-ca.crt")
        text = json.dumps([plays, _fetch_tasks()]).lower()
        self.assertNotIn('"validate_certs": false', text)
        self.assertNotIn('"validate_certs": "false"', text)

    def test_the_fetch_runs_only_where_the_lab_ca_is_configured(self):
        # gate1_fetch.yml sets no ca_path itself, so each play that includes it must give one.
        plays = _plays()
        for i, p in enumerate(plays):
            includes = [t for t, _ in _leaves(p["tasks"])
                        if str(_module(t)[1]).endswith("gate1_fetch.yml")]
            if includes:
                self.assertIn("ca_path", p["module_defaults"]["ansible.builtin.uri"], "play %d" % i)


class ReadOnly(unittest.TestCase):
    def test_play_is_read_only(self):
        for where, t, in_always, inc in _all_leaves():
            if where == "fetch":
                continue
            host = where in ("play 1", "play 2", "play 4")
            self.assertEqual(violations(t, in_always, inc, host_play=host), [], "%s: %s" % (where, t.get("name")))

    def test_fetch_is_read_only(self):
        seen = 0
        for where, t, in_always, inc in _all_leaves():
            if where != "fetch":
                continue
            seen += 1
            self.assertEqual(violations(t, in_always, inc), [], t.get("name"))
        self.assertGreaterEqual(seen, 7)

    def test_the_rule_engine_catches_a_write(self):
        # Without these, a broken rule could pass every real task by saying nothing.
        def bad(module, args, always=False):
            return violations({"name": "x", "ansible.builtin." + module: args}, always, ALLOWED_FETCH_INCLUDES)
        self.assertTrue(bad("command", {"argv": ["rm", "-rf", "/"]}))
        self.assertTrue(bad("command", {"argv": ["dnf", "install", "x"]}))
        self.assertTrue(bad("command", {"argv": ["podman", "rm", "nexus"]}))
        self.assertTrue(bad("command", {"argv": ["dnf", "repoquery", "--installed", "x"]}))
        self.assertTrue(bad("command", {"argv": ["find", "/", "-delete"]}))
        self.assertTrue(bad("command", {"cmd": "python3 -c print(1)"}))
        self.assertTrue(bad("shell", "echo hi > /etc/x"))
        self.assertTrue(bad("shell", "skopeo copy docker://a docker://b"))
        good = "set -o pipefail; skopeo inspect --raw --no-creds {{ ('docker://' ~ __tag_ref) | quote }} | sha256sum"
        self.assertEqual(bad("shell", {"cmd": good, "executable": "/bin/bash"}), [])
        self.assertTrue(bad("shell", {"cmd": good}))  # no bash, so no pipefail
        self.assertTrue(bad("shell", {"cmd": good.replace("set -o pipefail; ", ""), "executable": "/bin/bash"}))
        self.assertTrue(bad("shell", {"cmd": good.replace(" | quote", ""), "executable": "/bin/bash"}))
        self.assertTrue(bad("uri", {"url": "https://x", "body": "{}"}))
        self.assertTrue(bad("command", {"argv": ["dnf", "repoquery", "--cacheonly", "x"]}))  # no logdir
        self.assertEqual(bad("command", {"argv": ["dnf", "repoquery", "--cacheonly", "--setopt=logdir=" + TEMP, "x"]}),
                         [])

        def host(module, args, **more):
            task = {"name": "x", "ansible.builtin." + module: args}
            task.update(more)
            return violations(task, False, ALLOWED_FETCH_INCLUDES, host_play=True)
        self.assertTrue(host("copy", {"dest": "{{ __out }}/a", "content": "x"}))
        self.assertTrue(host("file", {"path": "{{ __out }}/a", "state": "directory"}))
        self.assertTrue(host("copy", {"dest": "{{ __out }}/a", "content": "x"}, delegate_to="localhost"))  # no become
        self.assertEqual(host("copy", {"dest": "{{ __out }}/a", "content": "x"}, delegate_to="localhost",
                              become=False), [])
        self.assertTrue(bad("uri", {"url": "https://x", "method": "POST"}))
        self.assertTrue(bad("get_url", {"url": "https://x", "dest": "/etc/x"}))
        self.assertTrue(bad("copy", {"dest": "/etc/x", "content": "x"}))
        self.assertTrue(bad("file", {"path": "/etc", "state": "absent"}))
        self.assertTrue(bad("file", {"path": TEMP, "state": "absent"}, always=False))
        self.assertTrue(bad("file", {"path": "{{ __out }}/a", "state": "touch"}))
        self.assertTrue(bad("include_tasks", "tasks/other.yml"))
        self.assertTrue(bad("package", {"name": "x"}))
        self.assertTrue(bad("service", {"name": "x", "state": "stopped"}))
        self.assertEqual(bad("file", {"path": TEMP, "state": "absent"}, always=True), [])
        self.assertEqual(bad("uri", {"url": "https://x"}), [])

    def test_rpm_and_dnf_only_query(self):
        modes, dnf = set(), 0
        for where, t, _, _ in _all_leaves():
            name, args = _module(t)
            if name != "command":
                continue
            w = _words(args)
            if w[0] == "rpm":
                self.assertIn(w[1], RPM_MODES, t["name"])
                modes.add(w[1])
            if w[0] == "dnf":
                dnf += 1
                self.assertEqual(w[1], "repoquery", t["name"])
                # A refresh would write to /var/cache/dnf. The walk writes nothing on a host but its temp folder.
                self.assertTrue({"--cacheonly", "-C"} & set(w), "%s: dnf must carry --cacheonly" % t["name"])
        # Not vacuous: every query form is used.
        self.assertEqual(modes, set(RPM_MODES))
        self.assertGreaterEqual(dnf, 1)

    def test_every_read_task_skips_check_mode_and_is_not_a_change(self):
        for where, t, _, _ in _all_leaves():
            name, _ = _module(t)
            if name in ("command", "shell", "uri", "get_url", "slurp"):
                self.assertIs(t.get("check_mode"), False, "%s: %s" % (where, t["name"]))
            if name in ("command", "shell", "uri", "get_url"):
                self.assertIs(t.get("changed_when"), False, "%s: %s" % (where, t["name"]))

    def test_every_assert_names_what_failed(self):
        count = 0
        for where, t, _, _ in _all_leaves():
            if _module(t)[0] == "assert":
                count += 1
                self.assertTrue(_module(t)[1].get("fail_msg"), "%s: %s" % (where, t["name"]))
        self.assertGreaterEqual(count, 7)

    def test_helper_commands_run_the_helper_by_its_own_path(self):
        subs = set()
        for where, t, _, _ in _all_leaves():
            name, args = _module(t)
            if name == "command" and _words(args)[0] == "python3":
                w = _words(args)
                self.assertEqual(w[1], "-I")
                self.assertEqual(w[2], "{{__script}}")
                subs.add(w[3])
        self.assertEqual(subs, {"reads", "check", "compare"})
        self.assertEqual(_plays()[0]["vars"]["__script"], "{{ playbook_dir }}/files/trace_chain.py")


class Secrets(unittest.TestCase):
    NAMES = ("gitlab_api_token", "nexus_admin_password")

    def test_token_tasks_are_no_log(self):
        holders = 0
        for where, t, _, _ in _all_leaves():
            if any(n in json.dumps(t) for n in self.NAMES):
                holders += 1
                self.assertIs(t.get("no_log"), True, "%s: %s" % (where, t["name"]))
        self.assertGreaterEqual(holders, 2)  # the GitLab loop and the vetting store loop
        for i, play in enumerate(_plays()):
            if any(n in json.dumps(play.get("module_defaults", {})) for n in self.NAMES):
                for t, _ in _leaves(play["tasks"]):
                    if _module(t)[0] == "uri":
                        self.assertIs(t.get("no_log"), True, "play %d: %s" % (i, t["name"]))

    def test_no_loop_reads_a_fetch_register(self):
        # A fetch register keeps each request, headers included, so the token is in it. no_log hides the
        # task's own output only. A loop over the register would print the whole item when a task fails or at -v.
        # Only the no_log task that slims the results may touch them.
        for where, t, _, _ in _all_leaves():
            reads = dict((k, v) for k, v in t.items() if k != "register")  # making the register is fine
            if "__got_" in json.dumps(reads):
                self.assertIs(t.get("no_log"), True, "%s: %s reads a fetch register without no_log" % (where, t["name"]))
                self.assertEqual(_module(t)[0], "set_fact", "%s: %s" % (where, t["name"]))
                self.assertNotIn("loop", t)
            if where == "fetch" and t.get("no_log") is not True:
                self.assertNotIn(".results", json.dumps(t), "%s: loops over raw results" % t["name"])
                self.assertNotIn("item.item", json.dumps(t), t["name"])
        # What the loops read is the slim list, and it holds no header or body.
        gather = [t for t in _fetch_tasks() if t.get("name") == "Fetch | Gather the answers"][0]
        text = _module(gather)[1]["__answers"]
        for keep in ("'save'", "'source'", "'missing_ok'", "'status'", "'msg'"):
            self.assertIn(keep, text)
        for leak in ("invocation", "headers", "PRIVATE-TOKEN", "url_password", "content", "'url'"):
            self.assertNotIn(leak, text)
        self.assertIn("[:200]", text)
        self.assertIn("default(-1)", text)
        loops = [t for t in _fetch_tasks() if t.get("loop") == "{{ __answers }}"]
        self.assertEqual(len(loops), 2)

    def test_no_secret_in_the_play_vars_or_defaults(self):
        for play in _plays():
            text = json.dumps([play.get("vars", {}), play.get("module_defaults", {})])
            for n in self.NAMES:
                self.assertNotIn(n, text)

    def test_no_token_in_url(self):
        urls = []
        for where, t, _, _ in _all_leaves():
            name, args = _module(t)
            if name in ("uri", "get_url"):
                urls.append(args["url"])
        self.assertGreaterEqual(len(urls), 4)
        for url in urls:
            for bad in ("token", "password", "@"):
                self.assertNotIn(bad, url.lower(), url)

    def test_each_source_signs_in_the_way_its_store_expects(self):
        by = {}
        for t in _fetch_tasks():
            if _module(t)[0] == "uri":
                by[t["name"].split("|")[1].strip()] = _module(t)[1]
        gl, vr, tr = by["GitLab reads"], by["Vetting store reads"], by["Target store reads"]
        self.assertEqual(list(gl["headers"]), ["PRIVATE-TOKEN"])
        self.assertNotIn("url_password", gl)
        self.assertEqual(vr["url_username"], "admin")
        self.assertIs(vr["force_basic_auth"], True)
        self.assertNotIn("headers", vr)
        for key in ("headers", "url_username", "url_password", "force_basic_auth"):
            self.assertNotIn(key, tr)  # target-raw reads are anonymous


class TempFolder(unittest.TestCase):
    def _block(self):
        blocks = [t for t in _plays()[4]["tasks"] if "block" in t and any(
            _module(x)[0] == "tempfile" for x in t["block"])]
        self.assertEqual(len(blocks), 1)
        return blocks[0]

    def test_temp_folder_removed_in_always(self):
        b = self._block()
        made = [t for t in b["block"] if _module(t)[0] == "tempfile"]
        self.assertEqual(len(made), 1)
        self.assertEqual(made[0]["register"], "__tmp")
        gone = [t for t in b["always"] if _module(t)[0] == "file"]
        self.assertEqual(len(gone), 1)
        args = _module(gone[0])[1]
        self.assertEqual((args["path"], args["state"]), (TEMP, "absent"))
        self.assertEqual(gone[0]["when"], "__tmp.path is defined")  # a failed tempfile must not fail the cleanup

    def test_every_download_goes_in_the_temp_folder(self):
        gets = [_module(t)[1] for t, _ in _leaves(_plays()[4]["tasks"]) if _module(t)[0] == "get_url"]
        self.assertTrue(gets)
        for args in gets:
            self.assertTrue(args["dest"].startswith(TEMP + "/"), args["dest"])
        # Only the candidate block downloads, so nothing outside it leaves a package behind.
        all_gets = [t for _, t, _, _ in _all_leaves() if _module(t)[0] == "get_url"]
        self.assertEqual(len(all_gets), len(gets))

    def test_the_downloaded_files_are_only_read(self):
        # Each command that names the temp folder is a query, so no package is installed from it.
        for t, _ in _leaves(_plays()[4]["tasks"]):
            name, args = _module(t)
            if name == "command" and TEMP in json.dumps(args):
                w = _words(args)
                self.assertIn(w[0], ("sha256sum", "rpm", "dnf"), t["name"])
                if w[0] == "rpm":
                    self.assertIn(w[1], ("-qp", "-Kv"), t["name"])

    def test_dnf_logs_go_in_the_temp_folder(self):
        # As root, dnf appends to /var/log. The only place the walk may write on a host is the temp folder.
        found = []
        for where, t, _, _ in _all_leaves():
            name, args = _module(t)
            if name == "command" and _words(args)[0] == "dnf":
                found.append(where)
                self.assertIn("--setopt=logdir=" + TEMP, args["argv"], t["name"])
                self.assertIn("--cacheonly", args["argv"], t["name"])
        self.assertEqual(found, ["play 4"])  # and nowhere else, so play 2 no longer runs dnf

    def test_the_dnf_lookup_runs_inside_the_temp_folder_block_and_without_downloads(self):
        block = [t for t in _plays()[4]["tasks"] if "block" in t and any(
            _module(x)[0] == "tempfile" for x in t["block"])][0]
        tasks = block["block"]
        kinds = [_module(t)[0] for t in tasks]
        self.assertEqual(kinds[0], "tempfile")
        self.assertNotIn("when", tasks[0])  # made whether or not there is anything to download
        dnf = [i for i, t in enumerate(tasks) if _module(t)[0] == "command" and _words(_module(t)[1])[0] == "dnf"]
        self.assertEqual(len(dnf), 1)
        self.assertLess(dnf[0], kinds.index("get_url"))
        saves = json.dumps(tasks[dnf[0] + 1])
        self.assertIn("from_repo.txt", saves)
        self.assertIn("from_repo.rc", saves)
        self.assertEqual(tasks[dnf[0] + 1].get("delegate_to"), "localhost")

    def test_pilot01_saves_the_sha256sum_code(self):
        task = [t for t in _plays()[2]["tasks"] if t.get("name") == "Pilot 01 | The package side"][0]
        sha = [t for t in task["block"] if t.get("name") == "L1 | The file's sha256"][0]
        self.assertIs(sha.get("failed_when"), False)
        saved = json.dumps([t for t in task["block"] if "loop" in t][0]["loop"])
        self.assertIn("sha256sum.rc", saved)
        self.assertIn("sha256sum.txt", saved)


class Ordering(unittest.TestCase):
    def test_window_check_first(self):
        first = _plays()[0]["tasks"][0]
        name, args = _module(first)
        self.assertEqual(name, "assert")
        text = json.dumps(first)
        self.assertIn("0140", text)
        self.assertIn("0235", text)
        self.assertIn("now(utc=true", text)
        self.assertTrue(args["fail_msg"])

    def test_trace_file_required(self):
        tasks = _plays()[0]["tasks"]
        idx = [i for i, t in enumerate(tasks)
               if _module(t)[0] == "assert" and "trace_file is defined" in json.dumps(t)]
        self.assertEqual(len(idx), 1)
        self.assertIn("trace_file", _module(tasks[idx[0]])[1]["fail_msg"])
        # Nothing is made or read before it, except the window check.
        self.assertLessEqual(idx[0], 1)
        self.assertEqual(_module(tasks[idx[0] - 1])[0], "assert")

    def test_idle_check_does_not_take_lock(self):
        text = json.dumps([_plays(), _fetch_tasks()])
        self.assertNotIn("flock", text)
        tasks = [t for t, _ in _leaves(_plays()[1]["tasks"])]
        cmds = [_words(_module(t)[1]) for t in tasks if _module(t)[0] == "command"]
        self.assertTrue([c for c in cmds if c[:2] == ["podman", "ps"]])
        self.assertTrue([c for c in cmds if c[0] == "lslocks"])
        # The container names are compared as a set, never as the text of a list.
        self.assertIn("difference(__store_containers)", text)
        self.assertNotIn("== [", text)
        self.assertIn("/.import.lock", json.dumps(_plays()[1]["vars"]))
        # Before the first read, and again after the last, each saved and each asserted.
        names = [t["name"] for t in tasks]
        before = [i for i, n in enumerate(names) if n.startswith("Idle before | The station is idle")]
        journal = [i for i, n in enumerate(names) if n.startswith("Journal | Read")]
        after = [i for i, n in enumerate(names) if n.startswith("Idle after | The station is still idle")]
        self.assertTrue(before and journal and after)
        self.assertLess(before[0], journal[0])
        self.assertGreater(after[0], journal[0])
        saved = json.dumps(tasks)
        self.assertIn("import01/idle-before.txt", saved)
        self.assertIn("import01/idle-after.txt", saved)

    def test_the_podman_format_is_escaped_for_jinja(self):
        for t, _ in _leaves(_plays()[1]["tasks"]):
            if _module(t)[0] == "command" and _words(_module(t)[1])[:2] == ["podman", "ps"]:
                self.assertEqual(_module(t)[1]["argv"][-1], "{{ '{{' }}.Names{{ '}}' }}")

    def test_the_verdict_comes_last_and_covers_both_results(self):
        last = _plays()[5]["tasks"][-1]
        text = json.dumps(last)
        self.assertEqual(_module(last)[0], "assert")
        self.assertIn("__check.rc == 0", text)
        self.assertIn("__compare.rc == 0", text)
        names = [t["name"] for t in _plays()[5]["tasks"]]
        # Both results are printed before the verdict can fail the play.
        self.assertLess(names.index("Check | The result"), names.index(last["name"]))
        self.assertLess(names.index("Compare | The result"), names.index(last["name"]))

    def test_the_stages_run_in_the_helpers_order(self):
        order = []
        for i in (0, 3, 5):
            for t, _ in _leaves(_plays()[i]["tasks"]):
                name, args = _module(t)
                if name == "command" and _words(args)[0] == "python3" and _words(args)[3] == "reads":
                    order.append(re.match(r"[a-z]+", _words(args)[5]).group(0))
        self.assertEqual(order, ["heads", "bundles", "store", "chain", "commits", "history", "records", "mrs", "heads"])
        self.assertEqual(order[1:-1], list(tc.STAGES))


class Fetch(unittest.TestCase):
    def test_fetch_writes_status_file(self):
        tasks = _fetch_tasks()
        names = [t["name"] for t in tasks]
        status = [t for t in tasks if _module(t)[0] == "copy" and _module(t)[1]["dest"].endswith(".status")]
        self.assertEqual(len(status), 1)
        self.assertEqual(_module(status[0])[1]["dest"], "{{ __out }}/{{ item.save }}.status")
        self.assertIn("item.status", _module(status[0])[1]["content"])
        # Saved after every fetch, and before the assert that can stop the play, so a failure leaves its status.
        uris = [i for i, t in enumerate(tasks) if _module(t)[0] == "uri"]
        self.assertEqual(len(uris), 3)
        self.assertGreater(tasks.index(status[0]), max(uris))
        final = tasks[-1]
        self.assertEqual(_module(final)[0], "assert")
        self.assertGreater(names.index(final["name"]), tasks.index(status[0]))

    def test_every_fetch_saves_the_answer_and_accepts_only_200_and_404(self):
        for t in _fetch_tasks():
            if _module(t)[0] == "uri":
                args = _module(t)[1]
                self.assertEqual(args["dest"], "{{ __out }}/{{ item.save }}")
                self.assertEqual(args["status_code"], [200, 404])
                self.assertIs(t["failed_when"], False)  # the assert below judges each answer
                self.assertIn("register", t)

    def test_a_404_passes_only_where_the_plan_allows_it(self):
        final = _fetch_tasks()[-1]
        that = _module(final)[1]["that"]
        self.assertIn("== 200", that)
        self.assertIn("== 404", that)
        self.assertIn("missing_ok", that)
        msg = _module(final)[1]["fail_msg"]
        for word in ("item.save", "item.source", "item.status", "item.msg"):
            self.assertIn(word, msg)

    def test_the_save_paths_are_checked_before_anything_is_fetched(self):
        tasks = _fetch_tasks()
        first = tasks[0]
        self.assertEqual(_module(first)[0], "assert")
        self.assertIn("'..' not in item.save.split('/')", json.dumps(first))
        self.assertEqual(tasks[1]["name"], "Fetch | Make the folders for the answers")

    def test_pilot_downloads_are_not_fetched_on_localhost(self):
        for t in _fetch_tasks():
            if _module(t)[0] in ("uri", "get_url"):
                self.assertNotIn("pilot-download", json.dumps(t.get("loop", "")).replace(
                    "rejectattr", "") if "selectattr" in str(t.get("loop")) else "")
        folders = [t for t in _fetch_tasks() if _module(t)[0] == "file"][0]
        self.assertIn("rejectattr('source', 'equalto', 'pilot-download')", folders["loop"])


class FactsAreSaved(unittest.TestCase):
    """Everything trace_chain.py reads from the host side is saved by some task."""

    def _text(self):
        with open(PLAYBOOK, encoding="utf-8") as f:
            return f.read()

    def test_every_host_fact_in_the_fixture_layout_is_saved_by_the_playbook(self):
        with open(LAYOUT, encoding="utf-8") as f:
            layout = json.load(f)
        text = self._text()
        checked = set()
        for rel in layout.values():
            if rel.startswith(("gitlab/", "target-raw/", "vet-raw/")):
                continue  # gate1_fetch.yml saves these, from what `reads` plans
            if "/imported/" in rel or "/runs/" in rel:
                needle = rel.rsplit("/", 1)[0]
            elif rel.startswith("pilot01/candidates/"):
                needle = "/" + rel.rsplit("/", 1)[1]
            else:
                needle = rel.rsplit("/", 1)[-1]
            checked.add(needle)
            self.assertIn(needle, text, "%s is read by the helper but no task saves it" % rel)
        self.assertGreaterEqual(len(checked), 18)
        for extra in ("snap-before.txt", "snap-after.txt", "idle-before.txt", "idle-after.txt", "check.txt", "check.rc"):
            self.assertIn(extra, text)

    def test_meta_json_holds_every_key_the_helper_reads(self):
        task = [t for t in _plays()[0]["tasks"] if t.get("name") == "Facts folder | Write meta.json"][0]
        meta = task["vars"]["meta"]
        want = set(tc._LAYOUT_KEYS) | {"trace_file", "bootc", "stamp", "target_registry"}
        self.assertEqual(set(meta), want)
        self.assertEqual(_module(task)[1]["dest"], "{{ gate1_out }}/meta.json")

    def test_the_layout_values_in_the_play_pass_the_helpers_own_rule(self):
        v = _plays()[0]["vars"]
        for key in ("__lock_path", "__system_manifest_path", "__catalog_dir"):
            self.assertTrue(tc._safe_rel(v[key]), key)

    def test_the_catalog_dir_is_where_the_lab_keeps_entries(self):
        # vet-git01's catalog project holds catalog/entries/<product>.yaml, not entries/<product>.yaml.
        self.assertEqual(_plays()[0]["vars"]["__catalog_dir"], "catalog/entries")

    def test_the_candidate_folders_match_the_stores_plan(self):
        # `reads store` saves each download under pilot01/candidates/<bundle>. The pilot play writes five files there.
        names = set()
        for t, _ in _leaves(_plays()[4]["tasks"]):
            if _module(t)[0] == "copy" and "item.item.save" in _module(t)[1]["dest"]:
                names.add(_module(t)[1]["dest"].rsplit("/", 1)[1])
        self.assertEqual(names, {"sha256.txt", "qp.txt", "filedigests.txt", "kv.txt", "kv.rc"})

    def test_the_facts_folders_exist_before_the_first_save(self):
        made = [t for t in _plays()[0]["tasks"] if t.get("name") == "Facts folder | Make it and its folders"][0]
        folders = set(made["loop"])
        for needed in ("pilot01", "pilot01/candidates", "pilot02", "import01", "import01/imported", "import01/runs"):
            self.assertIn(needed, folders)


def _strings(node):
    """Every string in a loaded YAML tree, keys and values."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for k, v in node.items():
            for s in _strings(k):
                yield s
            for s in _strings(v):
                yield s
    elif isinstance(node, list):
        for v in node:
            for s in _strings(v):
                yield s


JINJA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.S)
# A quoted string inside a Jinja expression that holds a backslash and an n.
NL_LITERAL = re.compile(r"""'[^']*\\+n[^']*'|"[^"]*\\+n[^"]*\"""")


class RealNewlines(unittest.TestCase):
    """Ansible 2.22 leaves a Jinja '\\n' as two characters, so a join('\\n') made one long line (live walk 2)."""

    def test_no_jinja_expression_holds_a_backslash_n_literal(self):
        bad = []
        for path in (PLAYBOOK, FETCH):
            for s in _strings(_load(path)):
                for expr in JINJA.findall(s):
                    if NL_LITERAL.search(expr):
                        bad.append(expr)
        self.assertEqual(bad, [], "use a variable holding a real newline, such as __nl, not '\\n' in Jinja")

    def test_the_raw_text_has_no_backslash_n_in_a_jinja_expression(self):
        # The same check on the file text, in case a double-quoted YAML string hides the literal from the loader.
        bad = []
        for path in (PLAYBOOK, FETCH):
            with open(path, encoding="utf-8") as f:
                for expr in JINJA.findall(f.read()):
                    if NL_LITERAL.search(expr):
                        bad.append(expr)
        self.assertEqual(bad, [])

    def test_nl_is_one_real_newline_in_every_play_that_uses_it(self):
        users = 0
        for play in _plays():
            uses = any("__nl" in s for s in _strings(play.get("tasks", [])))
            if uses:
                users += 1
                self.assertEqual(play["vars"].get("__nl"), "\n", play["name"])
        self.assertEqual(users, 3)   # the before snapshot play, the pilots' key list, the after snapshot play

    def test_the_key_files_and_both_snapshots_join_with_nl(self):
        for needle in ("__key_sums.results", "__snaps.before", "__snaps.after"):
            lines = [s for s in _strings(_plays()) if needle in s and "join(" in s]
            self.assertEqual(len(lines), 1, needle)
            self.assertIn("join(__nl)", lines[0])


if __name__ == "__main__":
    unittest.main()
