"""Tests for render, check, people and compare in gitlab_snapshot.py (PC-F1-S1, #186).
Run: run-tests.sh helpers."""
import contextlib
import hashlib
import io
import os
import re
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import gitlab_snapshot as g  # noqa: E402
import snapfix  # noqa: E402

import yaml  # noqa: E402  (the helper tests run where PyYAML is installed)

VET, DMZ = "vet-git01", "dmz-git01"
DATE = snapfix.DATE
ROOT = snapfix.ROOT
HEADER = re.compile(r"# [^\n]+\. Made by lab/playbooks/gitlab_snapshot\.yml \(PC-F1-S1, #186\)\. Do not edit\.")


def run(fn, *args):
    """(return code, printed text)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn(*args)
    return rc, buf.getvalue()


def tree_files(root):
    out = {}
    for dirpath, _, names in os.walk(root):
        for n in names:
            path = os.path.join(dirpath, n)
            with open(path, "rb") as f:
                out[os.path.relpath(path, root).replace(os.sep, "/")] = hashlib.sha256(f.read()).hexdigest()
    return out


def name_of_len(n):
    """A path of exactly n characters that Windows could hold: folders of 40 letters, then a file."""
    dirs = ""
    while n - len(dirs) > 60:
        dirs += "x" * 40 + "/"
    return dirs + "f" * (n - len(dirs))


class RenderBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name
        self.work = snapfix.make_work(self.tmp)
        self.gl = snapfix.out_dir(self.work)

    def render(self):
        return g.render(self.work, DATE)

    def files(self):
        return g._walk(self.gl)[0]

    def read(self, rel):
        with open(os.path.join(self.gl, *rel.split("/")), encoding="utf-8") as f:
            return f.read()

    def load(self, rel):
        return yaml.safe_load(self.read(rel))

    def projects(self):
        for host, info in snapfix.HOSTS.items():
            for name in info["projects"]:
                yield host, name


class LayoutTests(RenderBase):
    def test_layout(self):
        self.render()
        have = set(self.files())
        self.assertLessEqual({"README.md", "snapshot.yaml", "SHA256SUMS"}, have)
        for host in snapfix.HOSTS:
            for rel in ("instance.yaml", "group.yaml", "runners.yaml"):
                self.assertIn("%s/%s" % (host, rel), have)
        count = 0
        for host, name in self.projects():
            count += 1
            top = "%s/%s/" % (host, name)
            for rel in (name + ".bundle", "refs.yaml", "settings.yaml", "pipelines.yaml",
                        "merge-requests/index.yaml", "merge-requests/mr-30.yaml", "job-logs/index.yaml",
                        "job-logs/promote-auto.log", "job-logs/vet-drops.log"):
                self.assertIn(top + rel, have)
            for rel in snapfix.REPO_FILES:
                self.assertIn(top + "tree/" + rel, have)
        self.assertEqual(count, 9)
        acquire = "dmz-git01/acquire/records/"
        for rel in ("source.yaml", "acquire-feed/SHA256SUMS", "acquire-feed/records/feed/a.json",
                    "acquire-feed/part-feed.json", "acquire-ocp/part-ocp.json", "acquire-catalog/pins-catalog.json"):
            self.assertIn(acquire + rel, have)
        self.assertFalse([f for f in have if "/records/" in f and not f.startswith(acquire)])

    def test_tree_matches_tar(self):
        self.render()
        for host, name in self.projects():
            repo = snapfix.make_repo(name)
            want = {k: hashlib.sha256(v).hexdigest() for k, v in repo["files"].items()}
            got = tree_files(os.path.join(self.gl, host, name, "tree"))
            self.assertEqual(got, want, host + "/" + name)

    def test_bundle_is_copied_as_it_came(self):
        self.render()
        want = snapfix.make_repo("acquire")["bundle"]
        with open(os.path.join(self.gl, DMZ, "acquire", "acquire.bundle"), "rb") as f:
            self.assertEqual(f.read(), want)

    def test_refs_yaml(self):
        self.render()
        repo = snapfix.make_repo("acquire")
        self.assertEqual(self.load("dmz-git01/acquire/refs.yaml"),
                         {"default_branch": "main", "branches": {"main": repo["commit"]}, "tags": {}})

    def test_tags_and_branches_are_listed(self):
        repo = snapfix.make_repo("acquire", extra_branches=["feature"])
        tag = "1" * 40
        refs = repo["refs"] + "refs/tags/v1\t%s\n" % tag
        snapfix.put_git(self.work, DMZ, "acquire", repo=repo, refs=refs)
        self.render()
        doc = self.load("dmz-git01/acquire/refs.yaml")
        self.assertEqual(sorted(doc["branches"]), ["feature", "main"])
        self.assertEqual(doc["tags"], {"v1": tag})

    def test_old_output_is_removed(self):
        stale = os.path.join(self.gl, "old.txt")
        os.makedirs(self.gl)
        with open(stale, "w") as f:
            f.write("x")
        self.render()
        self.assertFalse(os.path.exists(stale))

    def test_bad_date_is_fault(self):
        for bad in ("", "2026-1-1", "../x", None):
            with self.assertRaises(g.Fault):
                g.render(self.work, bad)

    def test_snapshot_yaml(self):
        self.render()
        snap = self.load("snapshot.yaml")
        self.assertEqual(snap["date"], DATE)
        self.assertEqual(sorted(snap["hosts"]), [DMZ, VET])
        self.assertEqual(snap["hosts"][DMZ]["projects"], ["catalog", "acquire"])
        self.assertEqual(snap["limits"]["snap_mr_limit"], 30)
        self.assertEqual(snap["left_out"], {"deploy_keys": 0, "webhooks": 0})
        self.assertEqual(snap["records"][DMZ]["pipeline"], 301)


class GitSafetyTests(RenderBase):
    def put_tar(self, host="vet-git01", name="catalog", links=None, files=None, **kw):
        repo = snapfix.make_repo(name)
        body = dict(repo["files"])
        body.update(files or {})
        snapfix.put_git(self.work, host, name, repo=repo, tar=snapfix.tar_bytes(
            body, commit=kw.get("commit", repo["commit"]), links=links, empty_dirs=kw.get("empty_dirs", ())))

    def test_branch_moved_is_fault(self):
        head = snapfix.load_answer(self.work, VET, "p/catalog/branch-head.json")
        head["commit"]["id"] = "2" * 40
        snapfix.put_answer(self.work, VET, "p/catalog/branch-head.json", head)
        with self.assertRaises(g.Fault) as cm:
            self.render()
        self.assertIn("moved", str(cm.exception))

    def test_default_branch_name_moved_is_fault(self):
        snapfix.put_git(self.work, VET, "catalog", head="refs/heads/other\n",
                        refs="refs/heads/other\t%s\n" % snapfix.make_repo("catalog")["commit"])
        with self.assertRaises(g.Fault):
            self.render()

    def test_bad_refs_are_fault(self):
        for refs in ("refs/heads/main\tnot-a-sha\n", "refs/heads/main\n", "refs/other/x\t" + "1" * 40 + "\n"):
            snapfix.put_git(self.work, VET, "catalog", refs=refs)
            with self.assertRaises(g.Fault):
                self.render()

    def test_symlink_is_fault(self):
        self.put_tar(links={"link": "README.md"})
        with self.assertRaises(g.Fault) as cm:
            self.render()
        self.assertIn("link", str(cm.exception))

    def test_names_windows_cannot_hold_are_fault(self):
        for bad in ("a:b.txt", "CON", "con.txt", "dir/NUL.md", "trail.", "star*.txt", "q?.txt", "a\\b"):
            self.put_tar(files={bad: b"x"})
            with self.assertRaises(g.Fault, msg=bad):
                self.render()

    def test_path_length_counts_from_the_repo_root(self):
        prefix = "snapshots/%s/gitlab/%s/%s/tree/" % (DATE, VET, "catalog")
        self.put_tar(files={name_of_len(g.MAX_PATH - len(prefix)): b"x"})
        self.render()                                       # exactly 200 is allowed
        self.put_tar(files={name_of_len(g.MAX_PATH - len(prefix) + 1): b"x"})
        with self.assertRaises(g.Fault) as cm:
            self.render()
        self.assertIn("characters", str(cm.exception))

    def test_empty_folder_is_fault(self):
        self.put_tar(empty_dirs=["sub"])                    # that is how a submodule looks in an archive
        with self.assertRaises(g.Fault) as cm:
            self.render()
        self.assertIn("empty", str(cm.exception))

    def test_archive_of_another_commit_is_fault(self):
        self.put_tar(commit="3" * 40)
        with self.assertRaises(g.Fault):
            self.render()

    def test_archive_with_no_commit_stamp_is_fault(self):
        self.put_tar(commit=None)
        with self.assertRaises(g.Fault) as cm:
            self.render()
        self.assertIn("commit", str(cm.exception))

    def test_unreadable_tar_is_fault(self):
        snapfix.put_git(self.work, VET, "catalog", tar=b"this is not a tar file")
        with self.assertRaises(g.Fault):
            self.render()

    def test_missing_git_file_is_fault(self):
        os.remove(os.path.join(self.work, "tmp", "git", VET, "catalog.bundle"))
        with self.assertRaises(g.Fault):
            self.render()


class ContentTests(RenderBase):
    def test_yaml_sorted_and_headed(self):
        self.render()
        seen = 0

        def check_sorted(node, rel):
            if isinstance(node, dict):
                self.assertEqual(list(node), sorted(node, key=str), rel)
                for v in node.values():
                    check_sorted(v, rel)
            elif isinstance(node, list):
                for v in node:
                    check_sorted(v, rel)

        for rel in self.files():
            parts = rel.split("/")
            foreign = len(parts) > 2 and parts[2] in ("tree", "records") and not rel.endswith("/source.yaml")
            if not rel.endswith(".yaml") or foreign:
                continue
            seen += 1
            text = self.read(rel)
            self.assertRegex(text.split("\n", 1)[0], HEADER, rel)
            check_sorted(yaml.safe_load(text), rel)
        self.assertGreater(seen, 60)

    def test_multi_line_text_uses_block_style(self):
        text = g._yaml_text("a test file", {"b": "x", "a": "one\ntwo\n"})
        self.assertIn("a: |\n  one\n  two\n", text)
        self.assertTrue(text.index("a:") < text.index("b:"))
        self.assertNotIn("&id", g._yaml_text("a test file", {"p": [1], "q": [1]}))

    def test_volatile_fields_dropped(self):
        self.render()
        for host in snapfix.HOSTS:
            for runner in self.load("%s/runners.yaml" % host)["runners"]:
                for key in ("contacted_at", "ip_address", "online", "status", "token"):
                    self.assertNotIn(key, runner)
        for host, name in self.projects():
            text = self.read("%s/%s/settings.yaml" % (host, name))
            for key in ("last_activity_at", "next_run_at", "runners_token"):
                self.assertNotIn(key, text, "%s/%s" % (host, name))

    def test_planted_secrets_never_reach_the_output(self):
        self.render()
        self.assertGreater(len(snapfix.PLANTED), 20)
        for rel in self.files():
            with open(os.path.join(self.gl, *rel.split("/")), "rb") as f:
                data = f.read()
            for value in snapfix.PLANTED:
                self.assertNotIn(value.encode(), data, rel)

    def test_variable_names_are_kept_without_values(self):
        self.render()
        text = self.read("vet-git01/catalog/settings.yaml")
        self.assertIn("A_KEY", text)
        self.assertIn("B_KEY", text)
        doc = self.load("vet-git01/catalog/settings.yaml")
        self.assertTrue(all("value" not in v for v in doc["variables"]))

    def test_no_raw_json_in_out(self):
        self.render()
        stray = [f for f in self.files() if f.endswith(".json") and "/tree/" not in f and "/records/" not in f]
        self.assertEqual(stray, [])
        self.assertFalse([f for f in self.files() if f.startswith("tmp/") or "/tmp/" in f])

    def test_render_is_stable(self):
        self.render()
        first = os.path.join(self.tmp, "first")
        shutil.copytree(self.gl, first)
        self.render()
        a, b = tree_files(first), tree_files(self.gl)
        self.assertEqual(sorted(a), sorted(b))
        self.assertEqual([k for k in a if a[k] != b[k] and k not in ("snapshot.yaml", "SHA256SUMS")], [])

    def test_mr_and_pipeline_files(self):
        self.render()
        index = self.load("vet-git01/catalog/merge-requests/index.yaml")["merge_requests"]
        self.assertEqual(len(index), 3)
        one = self.load("vet-git01/catalog/merge-requests/mr-%d.yaml" % index[0]["iid"])
        self.assertEqual(sorted(one), ["approvals", "merge_request", "notes"])
        self.assertIn("approved", one["approvals"])
        pl = self.load("vet-git01/catalog/pipelines.yaml")["pipelines"]
        self.assertEqual(len(pl), 3)
        self.assertIn("jobs", pl[0])
        self.assertIn("bridges", pl[0])
        settings = self.load("vet-git01/catalog/settings.yaml")
        self.assertEqual(settings["approvals"]["status"], 404)
        self.assertEqual(settings["approval_rules"]["status"], 404)

    def test_logs_are_redacted_cut_and_named(self):
        secret = "gl" + "pat-" + "x" * 24
        jobs = [{"id": 50, "name": "a/b", "status": "success"}, {"id": 51, "name": "a-b", "status": "success"},
                {"id": 52, "name": "weird name!", "status": "failed"}]
        snapfix.put_jobs(self.work, VET, "catalog", jobs)
        snapfix.put_answer(self.work, VET, "p/catalog/log-50.txt",
                           data=snapfix.trace_text(50, "the key is %s\n" % secret, lines=20))
        meta = snapfix.load_meta(self.work)
        meta["limits"]["snap_log_head"] = 3
        meta["limits"]["snap_log_tail"] = 3
        snapfix.save_meta(self.work, meta)
        self.render()
        index = self.load("vet-git01/catalog/job-logs/index.yaml")
        self.assertEqual(index["cut"], {"head": 3, "tail": 3})
        files = {e["job_id"]: e["file"] for e in index["logs"]}
        self.assertEqual(files, {51: "a-b.log", 50: "a-b-50.log", 52: "weird-name-.log"})
        text = self.read("vet-git01/catalog/job-logs/a-b-50.log")
        self.assertNotIn(secret, text)
        self.assertNotIn("2026-11-30T20", text)                 # the timestamp prefix is gone
        entry = [e for e in index["logs"] if e["job_id"] == 50][0]
        self.assertGreater(entry["lines_total"], entry["lines_kept"])

    def test_a_log_that_was_not_saved_is_fault(self):
        os.remove(os.path.join(self.work, "tmp", "raw", VET, "p", "catalog", "log-1061.txt.status"))
        with self.assertRaises(g.Fault):
            self.render()

    def test_records_failing_nightly_stops_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = snapfix.make_work(tmp, nightly_status="failed")
            with self.assertRaises(g.Fault):
                g.render(work, DATE)

    def test_records_with_no_artifacts_are_noted(self):
        snapfix.put_answer(self.work, DMZ, "p/acquire/artifacts-1235.zip", status=404,
                           data=b'{"message": "404 Not Found"}')
        self.render()
        jobs = self.load("dmz-git01/acquire/records/source.yaml")["jobs"]
        by_name = {j["name"]: j for j in jobs}
        self.assertEqual(by_name["acquire-catalog"]["artifacts"], "none (status 404)")
        self.assertIn("record_files", by_name["acquire-feed"])

    def test_records_sums_that_do_not_match_are_fault(self):
        bad = snapfix.zip_bytes({"records/feed/a.json": b"changed", "SHA256SUMS": (
            "%s  records/feed/a.json\n" % ("0" * 64)).encode()})
        snapfix.put_answer(self.work, DMZ, "p/acquire/artifacts-1233.zip", data=bad)
        with self.assertRaises(g.Fault):
            self.render()


class ReadmeTests(RenderBase):
    SECTIONS = ["What this is", "How it was made", "What each file is", "What was left out, and why",
                "Which repo files built each project", "The limits used"]

    def test_sections_in_order(self):
        self.render()
        text = self.read("README.md")
        heads = re.findall(r"^## (.+)$", text, re.M)
        self.assertEqual(heads, self.SECTIONS)
        self.assertIn("lab/run-tools.sh ansible-playbook lab/playbooks/gitlab_snapshot.yml", text)

    def test_limits_section(self):
        self.render()
        text = self.read("README.md").split("## The limits used", 1)[1]
        for word in ("snap_mr_limit` = 30", "snap_pipeline_limit` = 10", "snap_jobs_limit` = 100",
                     "no log", "1500", "200 characters", "git config core.longpaths true"):
            self.assertIn(word, text)

    def test_left_out_uses_meta_counts(self):
        meta = snapfix.load_meta(self.work)
        meta["left_out"] = {"deploy_keys": 4, "webhooks": 7}
        snapfix.save_meta(self.work, meta)
        self.render()
        self.assertIn("4 deploy keys and 7 webhooks", self.read("README.md"))

    def test_readme_built_by(self):
        self.render()
        text = self.read("README.md")
        section = text.split("## Which repo files built each project", 1)[1].split("\n## ", 1)[0]
        for key, files in g.BUILT_BY.items():
            line = "- %s: %s" % (key, ", ".join("`%s`" % f for f in files))
            self.assertIn(line, section)
        for host in snapfix.HOSTS:
            for rel in g.HOST_FILES + ["lab/inventory/host_vars/%s.yml" % host]:
                self.assertIn("`%s`" % rel, section)
        paths = re.findall(r"`([^`]+)`", section)
        self.assertGreater(len(paths), 30)
        for path in paths:
            self.assertTrue(os.path.exists(os.path.join(ROOT, *path.rstrip("/").split("/"))), path)

    def test_every_project_has_a_built_by_entry(self):
        want = {"%s/%s" % (h, n) for h, n in self.projects()}
        self.assertEqual(set(g.BUILT_BY), want)

    def test_a_project_with_no_entry_is_fault(self):
        meta = snapfix.load_meta(self.work)
        meta["hosts"][DMZ]["expected"] = sorted(meta["hosts"][DMZ]["expected"] + ["extra"])
        snapfix.save_meta(self.work, meta)
        template = snapfix.fixture("projects.json")[0]
        items = [dict(template, id=i, path=n) for n, i in snapfix.PROJECT_IDS[DMZ].items()]
        items.append(dict(template, id=9, path="extra"))
        snapfix.put_answer(self.work, DMZ, "projects.json", items)
        with self.assertRaises(g.Fault):
            self.render()


class ChecksumTests(RenderBase):
    def test_sha256sums_cover_all_files(self):
        self.render()
        lines = self.read("SHA256SUMS").splitlines()
        listed = {}
        for line in lines:
            m = re.fullmatch(r"([0-9a-f]{64})  (\S.*)", line)
            self.assertTrue(m, line)
            listed[m.group(2)] = m.group(1)
        files = [f for f in self.files() if f != "SHA256SUMS"]
        self.assertEqual(sorted(listed), files)
        self.assertEqual([m.group(2) for m in map(lambda s: re.fullmatch(r"(\S+)  (.*)", s), lines)], files)
        for rel, digest in listed.items():
            with open(os.path.join(self.gl, *rel.split("/")), "rb") as f:
                self.assertEqual(hashlib.sha256(f.read()).hexdigest(), digest, rel)
        self.assertNotIn("SHA256SUMS", listed)

    def test_sums_in_the_acquire_records_are_not_confused_with_ours(self):
        self.render()
        self.assertIn("acquire-feed/SHA256SUMS", self.read("SHA256SUMS"))


class CheckTests(RenderBase):
    def setUp(self):
        super().setUp()
        self.render()

    def check(self):
        return run(g.check, self.work, ROOT)

    def test_check_ok(self):
        rc, out = self.check()
        self.assertEqual(rc, 0, out)
        self.assertIn("CHECK OK", out)

    def failing(self, needle):
        rc, out = self.check()
        self.assertEqual(rc, 1, out)
        self.assertIn(needle, out)

    def test_file_over_50mb_fails(self):
        path = os.path.join(self.gl, VET, "catalog", "tree", "big.bin")
        with open(path, "wb") as f:
            f.truncate(g.MAX_FILE_BYTES + 1)                # sparse, so it takes no disk
        self.failing("big.bin")

    def test_total_over_40mb_fails(self):
        for i in range(2):
            with open(os.path.join(self.gl, VET, "catalog", "tree", "part%d.bin" % i), "wb") as f:
                f.truncate(21_000_000)
        self.failing("total size")

    def test_missing_project_fails(self):
        shutil.rmtree(os.path.join(self.gl, DMZ, "acquire"))
        self.failing("dmz-git01/acquire")

    def test_missing_records_fails(self):
        os.remove(os.path.join(self.gl, DMZ, "acquire", "records", "source.yaml"))
        self.failing("records/source.yaml")

    def test_symlink_fails(self):
        link = os.path.join(self.gl, VET, "catalog", "tree", "link")
        try:
            os.symlink("README.md", link)
        except (OSError, NotImplementedError):
            self.skipTest("this machine cannot make symlinks")
        self.failing("symlink")

    def test_changed_file_fails_its_checksum(self):
        with open(os.path.join(self.gl, VET, "catalog", "settings.yaml"), "a") as f:
            f.write("# changed\n")
        self.failing("checksum")

    def test_extra_file_is_not_in_sums(self):
        with open(os.path.join(self.gl, VET, "catalog", "tree", "new.txt"), "w") as f:
            f.write("x")
        self.failing("SHA256SUMS does not list")

    def test_json_outside_tree_fails(self):
        with open(os.path.join(self.gl, VET, "raw.json"), "w") as f:
            f.write("{}")
        self.failing("JSON file")

    def test_yaml_that_does_not_read_back_fails(self):
        with open(os.path.join(self.gl, VET, "catalog", "settings.yaml"), "w") as f:
            f.write("a: [unclosed\n")
        self.failing("does not read back")

    def test_bundle_that_disagrees_with_refs_fails(self):
        path = os.path.join(self.gl, VET, "catalog", "refs.yaml")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        commit = snapfix.make_repo("catalog")["commit"]
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace(commit, "4" * 40))
        self.failing("does not list the refs")

    def test_a_file_that_is_not_a_bundle_fails(self):
        with open(os.path.join(self.gl, VET, "catalog", "catalog.bundle"), "wb") as f:
            f.write(b"not a bundle\n")
        self.failing("does not list the refs")

    def test_long_path_fails(self):
        prefix = "snapshots/%s/gitlab/%s/catalog/tree/" % (DATE, VET)
        rel = name_of_len(g.MAX_PATH - len(prefix) + 1)
        path = os.path.join(self.gl, VET, "catalog", "tree", *rel.split("/"))
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            f.write("x")
        self.failing("characters")

    def test_windows_name_fails(self):
        with open(os.path.join(self.gl, VET, "catalog", "tree", "a:b"), "w") as f:
            f.write("x")
        self.failing("Windows")

    def test_readme_paths_that_are_not_in_the_repo_fail(self):
        # Ruling 30: the repo files must be there. A root with none of them fails, it does not skip.
        with tempfile.TemporaryDirectory() as empty:
            rc, out = run(g.check, self.work, empty)
        self.assertEqual(rc, 1, out)
        self.assertIn("not in the repo", out)

    def test_one_missing_repo_path_fails(self):
        with tempfile.TemporaryDirectory() as root:
            for rel in re.findall(r"`([^`]+)`", self.read("README.md").split(
                    "## Which repo files built each project", 1)[1].split("\n## ", 1)[0]):
                path = os.path.join(root, *rel.rstrip("/").split("/"))
                if rel.endswith("/"):
                    os.makedirs(path, exist_ok=True)
                else:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    open(path, "w").close()
            rc, out = run(g.check, self.work, root)
            self.assertEqual(rc, 0, out)
            os.remove(os.path.join(root, "lab", "playbooks", "intake_job.yml"))
            rc, out = run(g.check, self.work, root)
        self.assertEqual(rc, 1)
        self.assertIn("lab/playbooks/intake_job.yml", out)

    def test_cli_check_and_render(self):
        rc, out = run(g.main, ["check", self.work, "--repo", ROOT])
        self.assertEqual(rc, 0, out)
        rc, out = run(g.main, ["render", self.work, "--date", DATE])
        self.assertEqual(rc, 0, out)
        self.assertIn("RENDER OK", out)
        rc, out = run(g.main, ["check", self.work, ROOT])
        self.assertEqual(rc, 2)


class PeopleTests(RenderBase):
    def setUp(self):
        super().setUp()
        self.render()

    def test_people_lists_names_and_emails(self):
        got = g.people(self.work)
        git = {(p["name"], p["email"]) for p in got if p["source"] == "git"}
        self.assertIn(("Administrator", "gitlab_admin_7a646f@example.com"), git)
        self.assertIn(("catalog-bot", "intake-bot@vet-git01"), git)
        self.assertIn(("catalog-bot", "acquire-bot@dmz-git01"), git)
        names = {p["name"] for p in got if p["source"] == "gitlab"}
        users = [u["name"] for u in self.load("vet-git01/instance.yaml")["users"]]
        members = [m["name"] for m in self.load("vet-git01/group.yaml")["members"]]
        self.assertTrue(users and members)
        self.assertLessEqual(set(users) | set(members), names)
        self.assertTrue(all(p["approved"] for p in got), [p for p in got if not p["approved"]])
        self.assertEqual(got, sorted(got, key=lambda p: (p["source"], p["name"], p["email"])))

    def test_a_new_address_is_not_approved(self):
        snapfix.put_git(self.work, VET, "catalog", people="Eve\teve@corp.example\tEve\teve@corp.example\n")
        got = g.people(self.work)
        self.assertEqual([p for p in got if not p["approved"]],
                         [{"source": "git", "name": "Eve", "email": "eve@corp.example", "approved": False}])
        rc, out = run(g.main, ["people", self.work])
        self.assertEqual(rc, 1)
        self.assertIn("eve@corp.example", out)
        self.assertIn("PEOPLE STOP", out)

    def test_a_malformed_people_line_is_fault(self):
        t, n = "\t", "\n"
        good = t.join(["Eve", "eve@corp.example", "Eve", "eve@corp.example"]) + n
        bad_lines = [
            "only one column" + n,
            t.join(["a", "b", "c"]) + n,
            t.join(["a", "b", "c", "d", "e"]) + n,
            t.join(["", "x@y.z", "", "x@y.z"]) + n,
        ]
        for bad in bad_lines:
            snapfix.put_git(self.work, VET, "catalog", people=good + bad)
            with self.assertRaises(g.Fault, msg=repr(bad)):
                g.people(self.work)
        snapfix.put_git(self.work, VET, "catalog", people=good + n + n)     # blank lines are fine
        g.people(self.work)

    def test_cli_people_ok(self):
        rc, out = run(g.main, ["people", self.work])
        self.assertEqual(rc, 0, out)
        self.assertIn("Administrator", out)

    def test_people_before_render_is_fault(self):
        shutil.rmtree(os.path.join(self.work, "out"))
        with self.assertRaises(g.Fault):
            g.people(self.work)


class CompareTests(RenderBase):
    def setUp(self):
        super().setUp()
        self.render()
        self.a = os.path.join(self.tmp, "a")
        shutil.copytree(os.path.join(self.work, "out"), self.a)

    def second(self):
        b = os.path.join(self.tmp, "b")
        shutil.copytree(os.path.join(self.work, "out"), b)
        return b

    def gl_of(self, out):
        return os.path.join(out, "snapshots", DATE, "gitlab")

    def test_compare_same(self):
        rc, out = run(g.compare, self.a, self.second())
        self.assertEqual((rc, out.strip()), (0, "COMPARE SAME"))

    def test_compare_ignores_run_fields(self):
        meta = snapfix.load_meta(self.work)
        meta["started_at"] = "2026-11-30T23:30:00Z"         # a later run: new started_at and nightly age
        snapfix.save_meta(self.work, meta)
        self.render()
        b = self.second()
        with open(os.path.join(self.gl_of(self.a), "snapshot.yaml"), encoding="utf-8") as f:
            self.assertNotEqual(self.read("snapshot.yaml"), f.read())
        # SHA256SUMS and bundle bytes (when refs.yaml is the same) are ignored as well.
        with open(os.path.join(self.gl_of(b), VET, "catalog", "catalog.bundle"), "ab") as f:
            f.write(b"different pack bytes")
        rc, out = run(g.compare, self.a, b)
        self.assertEqual((rc, out.strip()), (0, "COMPARE SAME"))

    def test_compare_lists_each_difference(self):
        b = self.second()
        gl = self.gl_of(b)
        with open(os.path.join(gl, VET, "catalog", "tree", "README.md"), "a") as f:
            f.write("more\n")
        os.remove(os.path.join(gl, VET, "intake", "pipelines.yaml"))
        with open(os.path.join(gl, VET, "new.yaml"), "w") as f:
            f.write("a: 1\n")
        # A bundle that changed along with its refs is a difference.
        refs = os.path.join(gl, VET, "bundles", "refs.yaml")
        with open(refs, "a") as f:
            f.write("extra: 1\n")
        with open(os.path.join(gl, VET, "bundles", "bundles.bundle"), "ab") as f:
            f.write(b"x")
        rc, out = run(g.compare, self.a, b)
        self.assertEqual(rc, 1)
        lines = out.strip().splitlines()
        self.assertIn("DIFF changed: vet-git01/catalog/tree/README.md", lines)
        self.assertIn("DIFF only in first: vet-git01/intake/pipelines.yaml", lines)
        self.assertIn("DIFF only in second: vet-git01/new.yaml", lines)
        self.assertIn("DIFF changed: vet-git01/bundles/refs.yaml", lines)
        self.assertIn("DIFF changed: vet-git01/bundles/bundles.bundle", lines)
        self.assertTrue(all(line.startswith("DIFF ") for line in lines), lines)

    def test_a_different_nightly_pipeline_is_a_difference(self):
        b = self.second()
        path = os.path.join(self.gl_of(b), "snapshot.yaml")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace("pipeline: 301", "pipeline: 302"))
        rc, out = run(g.compare, self.a, b)
        self.assertEqual(rc, 1)
        self.assertIn("DIFF changed: snapshot.yaml", out)

    def test_cli_compare(self):
        rc, out = run(g.main, ["compare", self.a, self.second()])
        self.assertEqual(rc, 0, out)
        rc, out = run(g.main, ["compare", self.a])
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
