"""Shape of gitlab_snapshot.yml and its two task files (PC-F1-S1, #186). Run through run-tests.sh helpers.

The snapshot must only read. These tests list every module the files may use and what each may do, so a
later edit that adds a write, a POST or a token in a log is caught here and not on the live lab. They also
keep the playbook and gitlab_snapshot.py in step: the files the helper reads must be files the play writes.
"""
import json
import os
import re
import sys
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
PLAYS = os.path.join(HERE, "..", "..")
PLAYBOOK = os.path.join(PLAYS, "gitlab_snapshot.yml")
HOST = os.path.join(PLAYS, "tasks", "gitlab_snap_host.yml")
FETCH = os.path.join(PLAYS, "tasks", "gitlab_snap_fetch.yml")
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))

import gitlab_snapshot as g  # noqa: E402

WORK = "{{ snap_work }}"
OUT_OK = ("{{ snap_work }}", "{{ __work }}")
SCRIPT = "{{ __script }}"
INCLUDES = ("gitlab_snap_host.yml", "gitlab_snap_fetch.yml")
PY_COMMANDS = ("pick-batch", "reads", "plan-git", "render", "check", "people")
GIT_COMMANDS = ("clone", "bundle", "archive", "for-each-ref", "symbolic-ref", "log", "rev-parse")
READ_ONLY_MODULES = ("set_fact", "assert", "debug", "fail", "stat")
SECRET_MARKERS = ("gitlab_api_token", "PRIVATE-TOKEN", "GIT_CONFIG_VALUE_0")
SENSITIVE_MARKERS = ("__sens_got", "__sens_answers", "pick-batch")


def _load(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _plays():
    return _load(PLAYBOOK)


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


def _files():
    """(label, leaves) for the three files."""
    return [("play", list(_leaves(_plays()[0]["tasks"]))),
            ("host", list(_leaves(_load(HOST)))),
            ("fetch", list(_leaves(_load(FETCH))))]


def _under(path, prefixes):
    return isinstance(path, str) and path.startswith(prefixes)


def _git_words(argv):
    """(subcommand, the words after it), skipping git's -C and -c options. -c may only set pack.threads."""
    i, bad = 1, []
    while i < len(argv) and argv[i].startswith("-"):
        if argv[i] == "-C":
            i += 2
        elif argv[i] == "-c":
            if argv[i + 1] != "pack.threads=1":
                bad.append("git -c %s is not allowed" % argv[i + 1])
            i += 2
        else:
            bad.append("git option %s is not allowed" % argv[i])
            i += 1
    return (argv[i] if i < len(argv) else ""), argv[i + 1:], bad


def violations(task, in_always, includes=INCLUDES):
    """Why a task is not read-only, as a list of sentences. Empty when it is allowed."""
    name, args = _module(task)
    label = task.get("name", "?")
    bad = []
    if name is None:
        return ["%s: no ansible.builtin module" % label]
    if name == "command":
        if not isinstance(args, dict) or set(args) - {"argv", "stdin"}:
            return ["%s: command takes argv (and stdin for pick-batch) only" % label]
        argv = [str(w) for w in args.get("argv", [])]
        if argv[:3] == ["python3", "-I", SCRIPT]:
            if len(argv) < 4 or argv[3] not in PY_COMMANDS:
                bad.append("%s: the helper command %r is not allowed" % (label, argv[3:4]))
            if "stdin" in args and argv[3:4] != ["pick-batch"]:
                bad.append("%s: only pick-batch takes stdin" % label)
        elif argv[:1] == ["git"]:
            sub, rest, why = _git_words(argv)
            bad.extend("%s: %s" % (label, w) for w in why)
            if sub not in GIT_COMMANDS:
                bad.append("%s: git %s is not allowed" % (label, sub))
            if sub == "clone" and "--bare" not in rest:
                bad.append("%s: git clone must be --bare" % label)
            if sub == "bundle" and rest[:1] not in (["create"], ["verify"]):
                bad.append("%s: git bundle may only create or verify" % label)
            if "stdin" in args:
                bad.append("%s: git takes no stdin" % label)
        else:
            bad.append("%s: command %r is not python3 -I <helper> or git" % (label, argv[:3]))
    elif name == "uri":
        if str(args.get("method", "GET")).upper() != "GET":
            bad.append("%s: uri may only GET" % label)
        for key in ("body", "body_format", "src"):
            if key in args:
                bad.append("%s: uri may not send %s" % (label, key))
    elif name == "copy":
        if not _under(args.get("dest"), OUT_OK):
            bad.append("%s: copy may only write under snap_work" % label)
        if args.get("remote_src") or "src" in args or "content" not in args:
            bad.append("%s: copy takes content only" % label)
    elif name == "file":
        state = args.get("state")
        if state == "absent":
            if not (in_always and args.get("path") == WORK + "/tmp"):
                bad.append("%s: file state=absent only removes snap_work/tmp, in always:" % label)
        elif state == "directory":
            if not _under(args.get("path"), OUT_OK):
                bad.append("%s: file may only make folders under snap_work" % label)
        else:
            bad.append("%s: file state %r is not allowed" % (label, state))
    elif name in ("include_tasks", "import_tasks"):
        target = args if isinstance(args, str) else args.get("file", "")
        if not str(target).endswith(includes):
            bad.append("%s: %s of %r is not allowed" % (label, name, target))
    elif name not in READ_ONLY_MODULES:
        bad.append("%s: module %s is not allowed" % (label, name))
    return bad


def _uris(label):
    return [t for l, leaves in _files() if l == label for t, _ in leaves if _module(t)[0] == "uri"]


class Shape(unittest.TestCase):
    def test_only_localhost(self):
        plays = _plays()
        self.assertEqual(len(plays), 1)
        self.assertEqual(plays[0]["hosts"], "localhost")
        self.assertEqual(plays[0]["connection"], "local")
        for path in (PLAYBOOK, HOST, FETCH):
            with open(path, encoding="utf-8") as f:
                self.assertNotIn("delegate_to", f.read(), path)

    def test_defaults(self):
        v = _plays()[0]["vars"]
        self.assertEqual(v["snap_hosts"], ["vet-git01", "dmz-git01"])
        self.assertEqual(v["snap_expected"], {
            "vet-git01": ["bundles", "catalog", "intake", "manifests", "promotions", "release", "vetting"],
            "dmz-git01": ["acquire", "catalog"]})
        self.assertEqual(v["snap_left_out"], {"deploy_keys": 0, "webhooks": 0})
        self.assertEqual((v["snap_mr_limit"], v["snap_pipeline_limit"], v["snap_jobs_limit"]), (30, 10, 100))
        self.assertEqual((v["snap_log_head"], v["snap_log_tail"], v["snap_records_max_age_h"]), (1500, 1500, 26))
        self.assertIs(v["snap_keep_raw"], False)
        self.assertTrue(v["snap_work"].startswith("/work/.gitlab-snap/"))
        self.assertEqual(v["__script"], "{{ playbook_dir }}/files/gitlab_snapshot.py")

    def test_every_limit_the_helper_knows_is_written_to_meta(self):
        meta = [t for t, _ in _files()[0][1] if t.get("name", "").endswith("Write meta.json")]
        self.assertEqual(len(meta), 1)
        content = meta[0]["ansible.builtin.copy"]["content"]
        for key in g.LIMIT_DEFAULTS:
            self.assertIn("'%s': %s | int" % (key, key), content)
        for word in ("'snap_date'", "'started_at'", "'left_out'", "'hosts'", "'expected'", "'api'", "'url'",
                     "'group'", "'limits'"):
            self.assertIn(word, content)
        self.assertNotIn("token", content.lower())

    def test_uri_defaults_use_the_lab_ca_and_the_hosts_token(self):
        play = _plays()[0]
        uri = play["module_defaults"]["ansible.builtin.uri"]
        self.assertEqual(uri["ca_path"], "{{ lab_secrets_dir }}/lab-ca.crt")
        self.assertIs(uri["validate_certs"], True)
        self.assertEqual(uri["timeout"], 120)
        self.assertEqual(uri["headers"]["PRIVATE-TOKEN"], "{{ hostvars[__host].gitlab_api_token }}")
        for path in (PLAYBOOK, HOST, FETCH):
            with open(path, encoding="utf-8") as f:
                self.assertNotRegex(f.read().lower(), r"validate_certs:\s*(false|no)")

    def test_window_check_first(self):
        first = _plays()[0]["tasks"][0]
        self.assertEqual(_module(first)[0], "assert")
        text = json.dumps(first)
        self.assertIn("0140", text)
        self.assertIn("0235", text)
        self.assertIn("utc=true", text)
        self.assertIn("fail_msg", text)

    def test_date_is_checked_and_work_folders_are_private(self):
        tasks = _plays()[0]["tasks"]
        text = json.dumps(tasks[:6])
        self.assertIn("snap_date is match", text)
        for sub in ("tmp/raw", "tmp/picked", "tmp/git"):
            self.assertIn(sub, text)
        made = [t for t in tasks[:6] if _module(t)[0] == "file"]
        self.assertTrue(made)
        for t in made:
            self.assertEqual(t["ansible.builtin.file"]["mode"], "0700")

    def test_tmp_removed_in_always(self):
        blocks = [t for t in _plays()[0]["tasks"] if "block" in t]
        self.assertEqual(len(blocks), 1)
        always = blocks[0]["always"]
        self.assertEqual(len(always), 1)
        t = always[0]
        self.assertEqual(t["ansible.builtin.file"], {"path": WORK + "/tmp", "state": "absent"})
        self.assertIn("snap_keep_raw", t["when"])

    def test_the_block_holds_the_hosts_and_the_results(self):
        block = [t for t in _plays()[0]["tasks"] if "block" in t][0]["block"]
        inc = block[0]
        self.assertEqual(inc["ansible.builtin.include_tasks"], "tasks/gitlab_snap_host.yml")
        self.assertEqual(inc["loop"], "{{ snap_hosts }}")
        self.assertEqual(inc["loop_control"]["loop_var"], "__host")
        argvs = [t["ansible.builtin.command"]["argv"][3] for t in block
                 if _module(t)[0] == "command"]
        self.assertEqual(argvs, ["render", "check", "people"])
        verdict = block[-1]
        self.assertEqual(_module(verdict)[0], "assert")
        self.assertIn("__check.rc == 0", json.dumps(verdict))


class ReadOnly(unittest.TestCase):
    def _check(self, label):
        seen = 0
        for l, leaves in _files():
            if l != label:
                continue
            for t, in_always in leaves:
                seen += 1
                self.assertEqual(violations(t, in_always), [], "%s: %s" % (l, t.get("name")))
        self.assertGreater(seen, 4)

    def test_play_is_read_only(self):
        self._check("play")

    def test_host_is_read_only(self):
        self._check("host")

    def test_fetch_is_read_only(self):
        self._check("fetch")

    def test_the_rule_engine_catches_a_write(self):
        # Without these, a broken rule could pass every real task by saying nothing.
        def bad(module, args, always=False):
            return violations({"name": "x", "ansible.builtin." + module: args}, always)
        self.assertTrue(bad("command", {"argv": ["rm", "-rf", "/"]}))
        self.assertTrue(bad("command", {"cmd": "git clone x"}))
        self.assertTrue(bad("command", {"argv": ["python3", "-c", "print(1)"]}))
        self.assertTrue(bad("command", {"argv": ["python3", "-I", SCRIPT, "compare", "a", "b"]}))
        self.assertTrue(bad("command", {"argv": ["python3", "-I", SCRIPT, "reads"], "stdin": "x"}))
        self.assertTrue(bad("command", {"argv": ["git", "push", "origin"]}))
        self.assertTrue(bad("command", {"argv": ["git", "clone", "x", "y"]}))  # not --bare
        self.assertTrue(bad("command", {"argv": ["git", "-c", "core.sshCommand=x", "log"]}))
        self.assertTrue(bad("command", {"argv": ["git", "-C", "a", "bundle", "unbundle", "b"]}))
        self.assertTrue(bad("shell", "echo hi"))
        self.assertTrue(bad("uri", {"url": "https://x", "method": "POST"}))
        self.assertTrue(bad("uri", {"url": "https://x", "body": "{}"}))
        self.assertTrue(bad("copy", {"dest": "/etc/x", "content": "x"}))
        self.assertTrue(bad("copy", {"dest": WORK + "/a", "src": "/etc/passwd"}))
        self.assertTrue(bad("file", {"path": "/etc", "state": "absent"}, always=True))
        self.assertTrue(bad("file", {"path": WORK + "/tmp", "state": "absent"}))  # not in always
        self.assertTrue(bad("file", {"path": WORK + "/a", "state": "touch"}))
        self.assertTrue(bad("include_tasks", "tasks/other.yml"))
        self.assertEqual(bad("command", {"argv": ["python3", "-I", SCRIPT, "pick-batch", "w", "h"],
                                         "stdin": "[]"}), [])
        self.assertEqual(bad("command", {"argv": ["git", "-C", "a", "-c", "pack.threads=1", "bundle",
                                                   "verify", "b"]}), [])
        self.assertEqual(bad("command", {"argv": ["git", "clone", "--bare", "--quiet", "u", "d"]}), [])
        self.assertEqual(bad("file", {"path": WORK + "/tmp", "state": "absent"}, always=True), [])
        self.assertEqual(bad("uri", {"url": "https://x"}), [])

    def test_every_leaf_does_not_check_or_change(self):
        for l, leaves in _files():
            for t, _ in leaves:
                if _module(t)[0] == "include_tasks":
                    continue
                self.assertIs(t.get("check_mode"), False, "%s: %s" % (l, t.get("name")))
                if _module(t)[0] not in ("assert", "debug", "fail"):
                    self.assertIs(t.get("changed_when"), False, "%s: %s" % (l, t.get("name")))

    def test_every_assert_has_a_fail_msg(self):
        seen = 0
        for l, leaves in _files():
            for t, _ in leaves:
                if _module(t)[0] == "assert":
                    seen += 1
                    self.assertTrue(t["ansible.builtin.assert"].get("fail_msg"), "%s: %s" % (l, t.get("name")))
        self.assertGreaterEqual(seen, 4)

    def test_assert_messages_never_render_empty(self):
        # Run 1 (2026-11-30) died because a fail_msg was all loop: it rendered empty when every read
        # passed, ansible-core made it None and assert rejected it. Text outside Jinja can't vanish.
        self.assertEqual(_literal_text("{% for r in x %}{{ r }}{% endfor %}"), "")
        self.assertEqual(_literal_text("{% if a %}A{% for r in x %}B{% endfor %}{% endif %}"), "")
        self.assertEqual(_literal_text("Reads: {% for r in x %}{{ r }}{% endfor %}"), "Reads:")
        seen = 0
        for l, leaves in _files():
            for t, _ in leaves:
                if _module(t)[0] != "assert":
                    continue
                args = t["ansible.builtin.assert"]
                for key in ("fail_msg", "success_msg", "msg"):
                    if key in args:
                        seen += 1
                        msg = args[key]
                        msg = " ".join(msg) if isinstance(msg, list) else str(msg)
                        self.assertTrue(_literal_text(msg), "%s: %s: %s" % (l, t.get("name"), key))
        self.assertGreaterEqual(seen, 4)


def _literal_text(msg):
    """The text of a Jinja string that always renders, whatever the variables hold."""
    msg = re.sub(r"\{#.*?#\}", "", msg, flags=re.S)
    block = re.compile(
        r"\{%-?\s*(for|if)\b(?:(?!\{%-?\s*(?:for|if)\b).)*?\{%-?\s*end(?:for|if)\s*-?%\}", re.S)
    while True:
        cut = block.sub("", msg)
        if cut == msg:
            break
        msg = cut
    msg = re.sub(r"\{\{.*?\}\}|\{%.*?%\}", "", msg, flags=re.S)
    return msg.strip()


class Secrets(unittest.TestCase):
    def test_token_tasks_are_no_log(self):
        seen = 0
        for l, leaves in _files():
            for t, _ in leaves:
                text = json.dumps(t)
                if _module(t)[0] == "uri" or any(m in text for m in SECRET_MARKERS):
                    seen += 1
                    self.assertIs(t.get("no_log"), True, "%s: %s" % (l, t.get("name")))
        self.assertGreaterEqual(seen, 3)

    def test_sensitive_tasks_are_no_log(self):
        seen = 0
        for l, leaves in _files():
            for t, _ in leaves:
                if any(m in json.dumps(t) for m in SENSITIVE_MARKERS):
                    seen += 1
                    self.assertIs(t.get("no_log"), True, "%s: %s" % (l, t.get("name")))
        self.assertGreaterEqual(seen, 4)  # the read, its gather, the bad list, pick-batch

    def test_sensitive_reads_have_no_dest(self):
        uris = _uris("fetch")
        sens = [t for t in uris if t["ansible.builtin.uri"].get("return_content")]
        plain = [t for t in uris if not t["ansible.builtin.uri"].get("return_content")]
        self.assertEqual(len(sens), 1)
        self.assertEqual(len(plain), 1)
        self.assertNotIn("dest", sens[0]["ansible.builtin.uri"])
        self.assertIn("selectattr('sensitive')", sens[0]["loop"])
        self.assertIn("rejectattr('sensitive')", plain[0]["loop"])
        self.assertTrue(plain[0]["ansible.builtin.uri"]["dest"].startswith("{{ __work }}/tmp/raw/"))

    def test_no_token_in_url(self):
        def urls(node):
            if isinstance(node, dict):
                for k, v in node.items():
                    if k == "url" and isinstance(v, str):
                        yield v
                    for x in urls(v):
                        yield x
            elif isinstance(node, list):
                for x in node:
                    for y in urls(x):
                        yield y
        seen = 0
        for path in (PLAYBOOK, HOST, FETCH):
            for u in urls(_load(path)):
                seen += 1
                for bad in ("token", "oauth2", "@"):
                    self.assertNotIn(bad, u.lower(), u)
        self.assertGreaterEqual(seen, 1)
        for t in _uris("fetch"):
            self.assertNotIn("@", t["ansible.builtin.uri"]["url"])
            self.assertNotIn("token", t["ansible.builtin.uri"]["url"].lower())

    def _clone(self):
        found = [t for t, _ in _files()[1][1]
                 if _module(t)[0] == "command" and "clone" in t["ansible.builtin.command"]["argv"]]
        self.assertEqual(len(found), 1)
        return found[0]

    def test_clone_uses_header_not_url(self):
        t = self._clone()
        argv = t["ansible.builtin.command"]["argv"]
        self.assertEqual(argv[:4], ["git", "clone", "--bare", "--quiet"])
        for word in argv:
            self.assertNotIn("@", str(word))
        env = t["environment"]
        self.assertEqual(env["GIT_CONFIG_COUNT"], "1")
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(env["GIT_SSL_CAINFO"], "{{ lab_secrets_dir }}/lab-ca.crt")
        self.assertTrue(env["GIT_CONFIG_KEY_0"].endswith("/.extraHeader"))
        self.assertTrue(env["GIT_CONFIG_KEY_0"].startswith("http."))
        value = env["GIT_CONFIG_VALUE_0"]
        self.assertIn("Authorization: Basic", value)
        self.assertIn("('oauth2:' ~ hostvars[__host].gitlab_api_token) | b64encode", value)
        self.assertIs(t["no_log"], True)

    def test_the_token_is_never_a_command_word(self):
        for _, leaves in _files():
            for t, _ in leaves:
                if _module(t)[0] == "command":
                    for word in t["ansible.builtin.command"]["argv"]:
                        self.assertNotIn("token", str(word).lower())


class Order(unittest.TestCase):
    def test_fetch_makes_folders_first(self):
        mods = [(_module(t)[0], t) for t, _ in _files()[2][1]]
        first_uri = [i for i, (m, _) in enumerate(mods) if m == "uri"][0]
        folders = [i for i, (m, t) in enumerate(mods)
                   if m == "file" and t["ansible.builtin.file"]["state"] == "directory"]
        self.assertTrue(folders)
        self.assertLess(folders[0], first_uri)
        t = mods[folders[0]][1]
        self.assertEqual(t["ansible.builtin.file"]["mode"], "0700")
        self.assertIn("{{ __work }}/tmp/raw/{{ __host }}/", t["ansible.builtin.file"]["path"])
        self.assertIn("rejectattr('sensitive')", t["loop"])
        self.assertIn("dirname", t["loop"])

    def test_six_stages_in_order(self):
        tasks = [t for t, _ in _files()[1][1]]
        stages = []
        for i, t in enumerate(tasks):
            if _module(t)[0] == "command":
                argv = t["ansible.builtin.command"]["argv"]
                if argv[3] == "reads":
                    self.assertEqual(argv[:3], ["python3", "-I", SCRIPT])
                    self.assertEqual(argv[4:6], [WORK, "{{ __host }}"])
                    stages.append(argv[6])
                    # The fetch of that stage follows its plan at once.
                    nxt = tasks[i + 1]
                    self.assertEqual(nxt["ansible.builtin.include_tasks"], "gitlab_snap_fetch.yml")
                    self.assertIn("__reads", nxt["vars"])
                    self.assertIn(t["register"], nxt["vars"]["__reads"])
        self.assertEqual(tuple(stages), g.STAGES)

    def test_the_clones_are_planned_after_projects(self):
        tasks = [t for t, _ in _files()[1][1]]
        names = []
        for t in tasks:
            if _module(t)[0] == "command":
                argv = t["ansible.builtin.command"]["argv"]
                names.append(argv[6] if argv[3] == "reads" else argv[3] if argv[0] == "python3" else argv[0])
        self.assertEqual(names.index("plan-git"), names.index("projects") + 1)
        self.assertEqual(names[names.index("projects") + 2], "git")
        self.assertLess(names.index("plan-git"), names.index("detail"))

    def test_bundle_and_tar_paths_are_absolute(self):
        tasks = [t for t, _ in _files()[1][1] if _module(t)[0] == "command"]
        found = set()
        for t in tasks:
            argv = [str(w) for w in t["ansible.builtin.command"]["argv"]]
            if argv[0] != "git" or "clone" in argv:
                continue
            self.assertEqual(argv[1], "-C", argv)
            self.assertTrue(argv[2].startswith(WORK + "/"), argv)
            sub, rest, _ = _git_words(argv)
            if sub == "bundle":
                path = rest[1]
                self.assertTrue(path.startswith(WORK + "/"), argv)
                found.add("bundle " + rest[0])
            elif sub == "archive":
                path = argv[argv.index("-o") + 1]
                self.assertTrue(path.startswith(WORK + "/"), argv)
                self.assertTrue(path.endswith(".tar"))
                found.add("archive")
        self.assertEqual(found, {"bundle create", "bundle verify", "archive"})

    def test_bundle_has_one_thread_and_takes_branches_and_tags(self):
        for t, _ in _files()[1][1]:
            argv = t.get("ansible.builtin.command", {}).get("argv", [])
            if "create" in argv:
                self.assertIn("pack.threads=1", argv)
                self.assertEqual(argv[-2:], ["--branches", "--tags"])
                return
        self.fail("no bundle create task")


class HelperFiles(unittest.TestCase):
    """The files the play writes are the files the helper reads (gitlab_snapshot.py _git_files, people)."""

    def _copies(self):
        return {os.path.basename(t["ansible.builtin.copy"]["dest"]).split("}}")[-1]: t
                for t, _ in _files()[1][1] if _module(t)[0] == "copy"}

    def test_git_outputs_match_the_work_folder_table(self):
        copies = self._copies()
        self.assertEqual(set(copies), {".refs.txt", ".head.txt", ".people.txt"})
        for t in copies.values():
            self.assertTrue(t["ansible.builtin.copy"]["dest"].startswith(
                WORK + "/tmp/git/{{ __host }}/{{ item.item.project }}"))
        wanted = {
            "for-each-ref": ["--format=%(refname)%09%(objectname)", "refs/heads", "refs/tags"],
            "symbolic-ref": ["HEAD"],
            "log": ["--all", "--format=%an%x09%ae%x09%cn%x09%ce"],
        }
        seen = set()
        for t, _ in _files()[1][1]:
            if _module(t)[0] != "command":
                continue
            argv = t["ansible.builtin.command"]["argv"]
            if argv[0] != "git":
                continue
            sub, rest, _ = _git_words(argv)
            if sub in wanted:
                seen.add(sub)
                self.assertEqual(rest, wanted[sub])
        self.assertEqual(seen, set(wanted))

    def test_the_people_file_is_written_from_the_log(self):
        text = json.dumps([t for t, _ in _files()[1][1]])
        self.assertIn(".people.txt", text)
        self.assertIn(".refs.txt", text)
        self.assertIn(".head.txt", text)


class DotFiles(unittest.TestCase):
    def _lines(self, name):
        path = os.path.join(ROOT, name)
        self.assertTrue(os.path.isfile(path), "%s is missing from the copied tree" % path)
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()

    def test_gitattributes_and_gitignore(self):
        attrs = self._lines(".gitattributes")
        self.assertIn("snapshots/** -text", attrs)
        self.assertIn("*.bundle binary", attrs)
        self.assertIn("# Snapshots keep exact bytes, so their checksums hold on every checkout (PC-F1-S1).", attrs)
        self.assertGreater(attrs.index("snapshots/** -text"), attrs.index("*.rpm binary"))
        ignore = self._lines(".gitignore")
        self.assertIn(".gitlab-snap/", ignore)
        self.assertTrue(any(l.startswith("#") and "gitlab_snapshot.yml" in l for l in ignore))


if __name__ == "__main__":
    unittest.main()
