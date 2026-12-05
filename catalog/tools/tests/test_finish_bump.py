"""Tests for finish_bump.py (story P1-F1-S10, #203).

Each test builds a throwaway git world: a bare "origin", a working clone with the real catalog files, a
Renovate branch made the way Renovate would make it, and a small fake GitLab API on localhost. The
measuring and the downloads are a fake backend, so nothing touches the network.
Run: python -m unittest discover -s catalog/tools/tests  (needs yaml and git: the catalog-tools image)"""
import contextlib
import http.server
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from unittest import mock

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
CATALOG = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)
import check_closure as cc  # noqa: E402
import finish_bump  # noqa: E402

TOKEN = "tok-secret-test"
D1, D2, D3 = ("sha256:" + c * 64 for c in "abc")
BOOTC_BASE = "quay.io/almalinuxorg/almalinux-bootc"
# The versions Renovate "bumps to" in these tests are far in the future (99.x), so a real bump of the catalog
# never reaches them. The version being replaced is always read from the catalog's own files.
NEW_RUNNER_EVR = "99.7.0-1"


def replace_once(text, old, new):
    assert text.count(old) == 1, f"{old!r} occurs {text.count(old)} times"
    return text.replace(old, new)


def load_yaml(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


# ---------------------------------------------------------------- the fake GitLab
class FakeGitLab:
    def __init__(self):
        self.mrs, self.notes, self.posts, self.tokens = [], {}, [], []
        self.fail_posts = False
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, payload):
                body = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _route(self):
                outer.tokens.append(self.headers.get("PRIVATE-TOKEN"))
                u = urllib.parse.urlsplit(self.path)
                m = re.match(r"^/api/v4/projects/([^/]+)/(.*)$", u.path)
                if not m or urllib.parse.unquote(m.group(1)) != "supply-chain/catalog" or self.headers.get("PRIVATE-TOKEN") != TOKEN:
                    return None, None
                return m.group(2), urllib.parse.parse_qs(u.query)

            def do_GET(self):
                rest, q = self._route()
                if rest == "merge_requests":
                    assert q["state"] == ["opened"]
                    return self._send(200, outer.mrs)
                m = re.match(r"^merge_requests/(\d+)/notes$", rest or "")
                if m:
                    return self._send(200, [{"body": b} for b in reversed(outer.notes.get(int(m.group(1)), []))])
                self._send(404, {"message": "nope"})

            def do_POST(self):
                rest, _ = self._route()
                m = re.match(r"^merge_requests/(\d+)/notes$", rest or "")
                length = int(self.headers.get("Content-Length") or 0)
                data = json.loads(self.rfile.read(length) or b"{}")
                if not m:
                    return self._send(404, {"message": "nope"})
                if outer.fail_posts:
                    return self._send(500, {"message": "boom"})
                iid = int(m.group(1))
                outer.notes.setdefault(iid, []).append(data["body"])
                outer.posts.append((iid, data["body"]))
                self._send(201, {"id": len(outer.posts)})

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/api/v4"

    def add_mr(self, branch):
        iid = len(self.mrs) + 1
        self.mrs.append({"iid": iid, "source_branch": branch, "state": "opened"})
        return iid

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


# ---------------------------------------------------------------- the fake measuring and downloading
class FakeBackend:
    def __init__(self, work):
        self.work = work
        self.calls = []
        self.records = {}     # id -> record dict, or a function old record -> new record
        self.sums = {}        # url -> text
        self.downloads = {}   # url -> sha256

    def _path(self):
        return os.path.join(self.work, "catalog", "sizing", "measured.json")

    def measure(self, args, baseline=False):
        self.calls.append((tuple(args), baseline))
        with open(self._path(), encoding="utf-8") as f:
            data = json.load(f)
        cand = load_yaml(os.path.join(self.work, "catalog", "sizing", "candidates.yaml"))
        if args[0] == "--only":
            new = self.records[args[1]]
            for i, r in enumerate(data):
                if r["id"] == args[1]:
                    data[i] = new(r) if callable(new) else new
                    break
            else:
                data.append(new)
        elif args == ["--rpm-only"]:
            pins = [ref.split("@", 1) for ref in cand["baseline"]["images"]]
            for i, r in enumerate(data):
                if r["ecosystem"] == "rpm" and r.get("enabled") and r.get("baseline"):
                    r["baseline"] = [dict(b, digest=pins[k][1]) for k, b in enumerate(r["baseline"])]
                    if r["id"] in self.records:
                        new = self.records[r["id"]]
                        data[i] = new(r) if callable(new) else new
        else:
            raise AssertionError(f"unexpected measure args {args}")
        with open(self._path(), "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent=1)
        return 0

    def download_sha256(self, url):
        return self.downloads[url]

    def fetch_text(self, url):
        return self.sums[url]


# ---------------------------------------------------------------- the git world
def git(path, *args, check=True):
    p = subprocess.run(["git", "-C", path, "-c", "user.name=test", "-c", "user.email=test@lab.invalid",
                        "-c", "commit.gpgsign=false", *args], capture_output=True, text=True)
    if check and p.returncode != 0:
        raise AssertionError(f"git {args} failed: {p.stderr}")
    return p.stdout.strip()


class FinishTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="finish-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.origin = os.path.join(self.tmp, "origin.git")
        self.work = os.path.join(self.tmp, "work")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        os.makedirs(os.path.join(self.work, "catalog", "sizing"))
        shutil.copytree(os.path.join(CATALOG, "entries"), os.path.join(self.work, "catalog", "entries"))
        for name in ("candidates.yaml", "measured.json"):
            shutil.copy(os.path.join(CATALOG, "sizing", name), os.path.join(self.work, "catalog", "sizing", name))
        subprocess.run(["git", "init", "-q", "-b", "main", self.work], check=True)
        git(self.work, "add", "-A")
        git(self.work, "commit", "-q", "-m", "seed")
        git(self.work, "remote", "add", "origin", self.origin)
        git(self.work, "push", "-q", "origin", "main")
        self.api = FakeGitLab()
        self.addCleanup(self.api.stop)
        self.backend = FakeBackend(self.work)
        self.cand_path = os.path.join(self.work, "catalog", "sizing", "candidates.yaml")

    # -- Renovate's part
    def renovate(self, branch, edit_candidates):
        """Make branch the way Renovate does: only candidates.yaml changes. Returns the merge request's iid."""
        git(self.work, "checkout", "-q", "-b", branch)
        with open(self.cand_path, encoding="utf-8", newline="") as f:
            text = f.read()
        with open(self.cand_path, "w", encoding="utf-8", newline="") as f:
            f.write(edit_candidates(text))
        git(self.work, "-c", "user.name=renovate-bot", "-c", "user.email=renovate-bot@lab.invalid",
            "commit", "-q", "-am", "chore(deps): update")
        git(self.work, "push", "-q", "origin", branch)
        git(self.work, "checkout", "-q", "main")
        return self.api.add_mr(branch)

    def cand(self):
        return load_yaml(self.cand_path)

    def show(self, branch, path):
        return git(self.origin, "show", f"{branch}:{path}")

    def entry(self, ref, cid):
        return self.show(ref, f"catalog/entries/{cid}.yaml")

    def head(self, branch):
        return git(self.origin, "rev-parse", branch)

    def run_finisher(self, token=TOKEN):
        out, err = io.StringIO(), io.StringIO()
        argv = ["--repo", self.work, "--api", self.api.url, "--project", "supply-chain/catalog"]
        with mock.patch.dict(os.environ, {"RENOVATE_TOKEN": token}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = finish_bump.main(argv, backend=self.backend)
        return code, out.getvalue(), err.getvalue()

    def oci_record(self, cid, pairs, total):
        return {"id": cid, "ecosystem": "oci", "enabled": True, "bytes": total, "method": "skopeo", "detail": "",
                "images": [{"ref": r, "digest": d, "amd64_digest": a, "layers": 3, "bytes": total, "new_bytes": total}
                           for r, d, a in pairs]}

    def rpm_runner_world(self, extra_package=None):
        """Renovate bumps gitlab-runner-rpm to NEW_RUNNER_EVR. The fake measure holds the new builds."""
        old = [p for p in next(c for c in self.cand()["rpm"] if c["id"] == "gitlab-runner-rpm")["packages"]]
        # The catalog's current version-release is read, not typed: both picks share one.
        evrs = {"-".join(cc.parse_nevra(p)[2:4]) for p in old}
        self.assertEqual(len(evrs), 1, evrs)
        self.old_evr, = evrs
        new = [p.replace(self.old_evr, NEW_RUNNER_EVR) for p in old]
        self.old_picks, self.new_picks = old, new

        def edit(text):
            for o, n in zip(old, new):
                text = replace_once(text, o, n)
            return text
        iid = self.renovate("renovate/gitlab-runner-rpm", edit)

        def measured(rec):
            rec = json.loads(json.dumps(rec))
            for pkg in rec["packages"]:
                if pkg["name"] == "gitlab-runner":
                    pkg.update(evr=NEW_RUNNER_EVR, size=40_000_000)
                elif pkg["name"] == "gitlab-runner-helper-images":
                    pkg.update(evr=NEW_RUNNER_EVR, size=560_000_000)
            if extra_package:
                rec["packages"].append(extra_package)
            return rec
        self.backend.records["gitlab-runner-rpm"] = measured
        return iid

    def gitlab_ee_world(self, branch="renovate/gitlab-ee-image"):
        ref = next(c for c in self.cand()["oci"] if c["id"] == "gitlab-ee-image")["ref"]
        self.old_ref, self.new_ref = ref, ref.rsplit(":", 1)[0] + ":99.7.0-ee.0"
        iid = self.renovate(branch, lambda t: replace_once(t, f"ref: {self.old_ref}", f"ref: {self.new_ref}"))
        self.backend.records["gitlab-ee-image"] = self.oci_record("gitlab-ee-image", [(self.new_ref, D1, D2)], 1_600_000_000)
        return iid

    def bootc_world(self, branch="renovate/almalinux-bootc-10.3"):
        refs = next(c for c in self.cand()["oci"] if c["id"] == "almalinux-bootc-10.3")["refs"]
        self.refs_old = refs
        self.new_newer = refs[1].rsplit("-", 1)[0] + "-29991231"
        iid = self.renovate(branch, lambda t: replace_once(t, f"      - {refs[1]}\n", f"      - {self.new_newer}\n"))
        entry = load_yaml(os.path.join(self.work, "catalog", "entries", "almalinux-bootc-10.3.yaml"))
        old_digests = [re.search(r"@(sha256:\w+)", i).group(1) for i in entry["source"]["images"]]
        self.old_digests = old_digests
        self.backend.records["almalinux-bootc-10.3"] = self.oci_record(
            "almalinux-bootc-10.3", [(refs[0], old_digests[0], D3), (self.new_newer, D1, D2)], 1_300_000_000)
        return iid

    def raw_world(self, cid, new_version):
        cand = next(c for c in self.cand()["raw"] if c["id"] == cid)
        self.old_url = cand["url"]
        self.old_version = finish_bump.DL_VERSION_RE.search(self.old_url).group(1)
        self.new_url = self.old_url.replace(self.old_version, new_version)
        self.new_version = new_version
        iid = self.renovate(f"renovate/{cid}", lambda t: replace_once(t, f"url: {self.old_url}", f"url: {self.new_url}"))
        self.backend.records[cid] = {"id": cid, "ecosystem": "raw", "enabled": True, "bytes": 33_000_000,
                                     "method": "HTTP HEAD Content-Length", "detail": "", "url": self.new_url}
        self.sha = "ab" * 32
        name = self.new_url.rsplit("/", 1)[-1]
        old_entry = load_yaml_text(self.entry("main", cid))
        sums_url = old_entry["source"]["checksums_url"].replace(self.old_version, new_version)
        self.backend.sums[sums_url] = f"{'1' * 64}  other_{name}\n{self.sha}  {name}\n"
        self.backend.downloads[self.new_url] = self.sha
        return iid


# ---------------------------------------------------------------- the tests
class Basics(FinishTestCase):
    def test_no_branches_exits_0(self):
        self.api.add_mr("feature/not-renovate")
        code, out, _ = self.run_finisher()
        self.assertEqual(code, 0)
        self.assertIn("FINISH none open", out)
        self.assertEqual(self.backend.calls, [])

    def test_unknown_branch_is_skipped(self):
        self.api.add_mr("renovate/no-such-product")
        code, out, _ = self.run_finisher()
        self.assertEqual(code, 0)
        self.assertIn("FINISH skipped renovate/no-such-product: no entry", out)

    def test_branch_slug_with_dashes_maps_to_id(self):
        self.assertEqual(finish_bump.branch_to_id("renovate/almalinux-bootc-10-3", ["almalinux-bootc-10.3", "syft"]),
                         "almalinux-bootc-10.3")
        self.assertEqual(finish_bump.branch_to_id("renovate/almalinux-bootc-10.3", ["almalinux-bootc-10.3"]),
                         "almalinux-bootc-10.3")
        self.assertEqual(finish_bump.branch_to_id("renovate/syft", ["almalinux-bootc-10.3", "syft"]), "syft")
        self.assertIsNone(finish_bump.branch_to_id("renovate/nope", ["syft"]))
        self.assertIsNone(finish_bump.branch_to_id("feature/syft", ["syft"]))

    def test_major_branch_maps_to_id(self):
        # separateMajorMinor is true, so a major update gets its own branch, renovate/major-<id> (#221).
        ids = ["almalinux-bootc-10.3", "gitlab-ee-image", "syft"]
        self.assertEqual(finish_bump.branch_to_id("renovate/major-gitlab-ee-image", ids), "gitlab-ee-image")
        self.assertEqual(finish_bump.branch_to_id("renovate/major-almalinux-bootc-10-3", ids), "almalinux-bootc-10.3")
        self.assertIsNone(finish_bump.branch_to_id("renovate/major-nope", ids))
        self.assertIsNone(finish_bump.branch_to_id("renovate/major-", ids))
        # an id that really starts with major- still matches itself first
        self.assertEqual(finish_bump.branch_to_id("renovate/major-x", ["major-x", "x"]), "major-x")

    def test_token_is_required(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("RENOVATE_TOKEN", None)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = finish_bump.main(["--repo", self.work, "--api", self.api.url, "--project", "x/y"],
                                        backend=self.backend)
        self.assertEqual(code, 2)


class Oci(FinishTestCase):
    def test_sync_oci_writes_digest_and_size(self):
        iid = self.gitlab_ee_world()
        old = self.entry("main", "gitlab-ee-image")
        old_digest = re.search(r"@(sha256:[0-9a-f]{64})", old).group(1)
        old_amd64 = re.search(r"amd64 manifest: (sha256:[0-9a-f]{64})", old).group(1)
        old_size = re.search(r"^size_bytes: (\d+)", old, re.M).group(1)
        code, out, _ = self.run_finisher()
        self.assertEqual(code, 0, out)
        expected = old.replace(f"{self.old_ref}@{old_digest}", f"{self.new_ref}@{D1}") \
                      .replace(old_amd64, D2).replace(f"size_bytes: {old_size}", "size_bytes: 1600000000")
        self.assertEqual(self.entry("renovate/gitlab-ee-image", "gitlab-ee-image"), expected)
        self.assertEqual(git(self.origin, "log", "-1", "--format=%an <%ae>", "renovate/gitlab-ee-image"),
                         "catalog-finisher <catalog-finisher@lab.invalid>")
        self.assertEqual([i for i, _ in self.api.posts], [iid])
        self.assertIn(("--only", "gitlab-ee-image"), [a for a, _ in self.backend.calls])

    def test_major_branch_is_finished(self):
        iid = self.gitlab_ee_world(branch="renovate/major-gitlab-ee-image")
        code, out, _ = self.run_finisher()
        self.assertEqual(code, 0, out)
        self.assertIn("FINISH done gitlab-ee-image", out)
        self.assertIn(f"{self.new_ref}@{D1}", self.entry("renovate/major-gitlab-ee-image", "gitlab-ee-image"))
        self.assertEqual([i for i, _ in self.api.posts], [iid])

    def test_sync_bootc_moves_newer_only(self):
        self.bootc_world()
        old = self.entry("main", "almalinux-bootc-10.3")
        code, out, _ = self.run_finisher()
        self.assertEqual(code, 0, out)
        new = self.entry("renovate/almalinux-bootc-10.3", "almalinux-bootc-10.3")
        images = yaml.safe_load(new)["source"]["images"]
        self.assertEqual(images[0], yaml.safe_load(old)["source"]["images"][0])
        self.assertEqual(images[1], f"{self.new_newer}@{D1}")
        old_note = re.search(r"amd64 manifests:((?:\s+sha256:\w+[,.]?)+)", old).group(1)
        new_note = re.search(r"amd64 manifests:((?:\s+sha256:\w+[,.]?)+)", new).group(1)
        old_ds, new_ds = re.findall(r"sha256:\w+", old_note), re.findall(r"sha256:\w+", new_note)
        self.assertEqual(new_ds, [old_ds[0], D2])
        self.assertIn("size_bytes: 1300000000", new)
        self.assertEqual(yaml.safe_load(new)["verification"], yaml.safe_load(old)["verification"])

    def test_bootc_bump_moves_baseline(self):
        self.bootc_world()
        code, out, _ = self.run_finisher()
        self.assertEqual(code, 0, out)
        cand = load_yaml_text(self.show("renovate/almalinux-bootc-10.3", "catalog/sizing/candidates.yaml"))
        old_cand = load_yaml_text(self.show("main", "catalog/sizing/candidates.yaml"))
        self.assertEqual(cand["baseline"]["images"][0], old_cand["baseline"]["images"][0])
        self.assertEqual(cand["baseline"]["images"][1], f"{self.new_newer}@{D1}")
        self.assertIn((("--rpm-only",), True), self.backend.calls)
        measured = json.loads(self.show("renovate/almalinux-bootc-10.3", "catalog/sizing/measured.json"))
        for rec in measured:
            if rec["ecosystem"] == "rpm" and rec.get("enabled") and rec.get("baseline"):
                self.assertIn(D1, [b["digest"] for b in rec["baseline"]], rec["id"])
        # With the new pin and the re-measured records, the closure check has no CLOSURE_STALE.
        pins = [i.split("@", 1)[1] for i in cand["baseline"]["images"]]
        picks = {c["id"]: c.get("packages") or [] for c in cand["rpm"]}
        catalog = cc.load_catalog(os.path.join(self.work, "catalog", "entries"))
        findings, _ = cc.check(catalog, measured, pins, picks)
        self.assertEqual([f.code for f in findings if f.code == "CLOSURE_STALE"], [])

    def test_branch_slug_with_dashes_is_finished(self):
        iid = self.bootc_world(branch="renovate/almalinux-bootc-10-3")
        code, out, _ = self.run_finisher()
        self.assertEqual(code, 0, out)
        self.assertNotIn("skipped", out)
        self.assertEqual([i for i, _ in self.api.posts], [iid])


def load_yaml_text(text):
    return yaml.safe_load(text)


class Raw(FinishTestCase):
    def test_sync_raw_checks_vendor_sum(self):
        iid = self.raw_world("syft", "99.58.0")
        old = self.entry("main", "syft")
        code, out, _ = self.run_finisher()
        self.assertEqual(code, 0, out)
        new = self.entry("renovate/syft", "syft")
        entry = yaml.safe_load(new)
        for key in ("url", "checksums_url", "checksums_bundle_url"):
            self.assertIn("v99.58.0/syft_99.58.0_", entry["source"][key])
            self.assertNotIn(self.old_version, entry["source"][key])
        self.assertEqual(entry["verification"]["sha256"], self.sha)
        self.assertEqual(entry["size_bytes"], 33_000_000)
        self.assertEqual(entry["verification"]["identity"], yaml.safe_load(old)["verification"]["identity"])
        # Nothing but the facts moved. Compare field by field, so a harmless layout change in the entry can't break this.
        before = yaml.safe_load(old)
        for key in ("id", "ecosystem", "license", "support_end", "owner", "description"):
            self.assertEqual(entry.get(key), before.get(key), key)
        self.assertEqual({k: v for k, v in entry["source"].items() if k not in ("url", "checksums_url", "checksums_bundle_url")},
                         {k: v for k, v in before["source"].items() if k not in ("url", "checksums_url", "checksums_bundle_url")})
        self.assertEqual({k: v for k, v in entry["verification"].items() if k not in ("sha256",)},
                         {k: v for k, v in before["verification"].items() if k not in ("sha256",)})
        self.assertEqual([i for i, _ in self.api.posts], [iid])

    def test_trivy_identity_moves_with_its_urls(self):
        self.raw_world("trivy", "99.77.0")
        code, out, _ = self.run_finisher()
        self.assertEqual(code, 0, out)
        entry = yaml.safe_load(self.entry("renovate/trivy", "trivy"))
        self.assertTrue(entry["verification"]["identity"].endswith("@refs/tags/v99.77.0"), entry["verification"])

    def test_raw_sum_mismatch_stops(self):
        iid = self.raw_world("syft", "99.58.0")
        self.backend.downloads[self.new_url] = "ef" * 32
        before = self.head("renovate/syft")
        code, out, err = self.run_finisher()
        self.assertEqual(code, 1)
        self.assertEqual(self.head("renovate/syft"), before)
        self.assertEqual(len(self.api.posts), 1)
        self.assertTrue(self.api.posts[0][1].startswith("FINISH FAILED syft: checksum mismatch"), self.api.posts[0][1])
        # The same failure tomorrow is not commented twice.
        code, _, _ = self.run_finisher()
        self.assertEqual(code, 1)
        self.assertEqual(len(self.api.posts), 1)

    def test_sync_galaxy_uses_the_published_sum(self):
        cand = next(c for c in self.cand()["raw"] if c["id"] == "ansible-community-general")
        old_v = cand["galaxy"].split("/")[2]
        new_v = "99.9.0"
        self.renovate("renovate/ansible-community-general",
                      lambda t: replace_once(t, f"galaxy: {cand['galaxy']}", f"galaxy: community/general/{new_v}"))
        old_entry = load_yaml_text(self.entry("main", "ansible-community-general"))
        new_url = old_entry["source"]["url"].replace(old_v, new_v)
        sha = "7a" * 32
        self.backend.records["ansible-community-general"] = {
            "id": "ansible-community-general", "ecosystem": "raw", "enabled": True, "bytes": 2_900_000,
            "method": "Galaxy API", "detail": "", "url": new_url, "sha256": sha}
        self.backend.downloads[new_url] = sha
        code, out, _ = self.run_finisher()
        self.assertEqual(code, 0, out)
        text = self.entry("renovate/ansible-community-general", "ansible-community-general")
        entry = yaml.safe_load(text)
        self.assertEqual(entry["source"]["url"], new_url)
        self.assertEqual(entry["verification"]["sha256"], sha)
        self.assertIn(f"versions/{new_v}/", entry["notes"])
        self.assertNotIn(old_v, entry["notes"])


class Rpm(FinishTestCase):
    def test_sync_rpm_updates_packages_and_measured(self):
        iid = self.rpm_runner_world()
        old = self.entry("main", "gitlab-runner-rpm")
        code, out, _ = self.run_finisher()
        self.assertEqual(code, 0, out)
        new = self.entry("renovate/gitlab-runner-rpm", "gitlab-runner-rpm")
        self.assertEqual(new, old.replace(self.old_evr, NEW_RUNNER_EVR).replace(
            f"size_bytes: {yaml.safe_load(old)['size_bytes']}", "size_bytes: 600000000"))
        self.assertEqual(yaml.safe_load(new)["source"]["packages"], self.new_picks)
        measured = json.loads(self.show("renovate/gitlab-runner-rpm", "catalog/sizing/measured.json"))
        rec = next(r for r in measured if r["id"] == "gitlab-runner-rpm")
        self.assertEqual({p["evr"] for p in rec["packages"] if p["name"].startswith("gitlab-runner")}, {NEW_RUNNER_EVR})
        self.assertEqual([i for i, _ in self.api.posts], [iid])
        self.assertIn("passes", self.api.posts[0][1])

    def test_comment_lists_person_steps(self):
        missing = {"name": "libnewdep", "evr": "1.0-1.el10", "arch": "x86_64", "size": 10, "repo": "baseos"}
        self.rpm_runner_world(extra_package=missing)
        code, out, _ = self.run_finisher()
        self.assertEqual(code, 0, out)
        body = self.api.posts[0][1]
        self.assertIn("support_end", body)
        # The date is whatever the copied entry holds today. A routine edit to it must not break this test.
        support_end = str(yaml.safe_load(self.entry("main", "gitlab-runner-rpm"))["support_end"])
        self.assertRegex(support_end, r"^\d{4}-\d{2}-\d{2}$")
        self.assertIn(support_end, body)
        self.assertIn("libnewdep-1.0-1.el10.x86_64", body)
        self.assertIn("CLOSURE_MISSING", body)
        self.assertIn("needed by gitlab-runner-rpm", body)


class Idempotence(FinishTestCase):
    def finish_twice(self, branch):
        code, _, _ = self.run_finisher()
        self.assertEqual(code, 0)
        head, calls, posts = self.head(branch), list(self.backend.calls), list(self.api.posts)
        self.assertEqual(len(posts), 1)
        code, out, _ = self.run_finisher()
        self.assertEqual(code, 0)
        self.assertIn("already finished", out)
        self.assertEqual(self.head(branch), head, "no new commit")
        self.assertEqual(self.api.posts, posts, "no new comment")
        self.assertEqual(self.backend.calls, calls, "a finished branch is not measured again")

    def test_idempotent(self):
        self.gitlab_ee_world()
        self.finish_twice("renovate/gitlab-ee-image")

    def test_idempotent_rpm(self):
        self.rpm_runner_world()
        self.finish_twice("renovate/gitlab-runner-rpm")

    def test_idempotent_bootc(self):
        self.bootc_world()
        self.finish_twice("renovate/almalinux-bootc-10.3")

    def test_idempotent_raw(self):
        self.raw_world("syft", "99.58.0")
        self.finish_twice("renovate/syft")

    def test_rebase_drops_the_commit_and_the_next_run_redoes_it(self):
        self.rpm_runner_world()
        self.run_finisher()
        # Renovate rebases: the branch is reset to its own commit, without the finisher's.
        sha = git(self.origin, "rev-parse", "renovate/gitlab-runner-rpm~1")
        git(self.origin, "update-ref", "refs/heads/renovate/gitlab-runner-rpm", sha)
        self.api.notes.clear()
        code, _, _ = self.run_finisher()
        self.assertEqual(code, 0)
        self.assertNotEqual(self.head("renovate/gitlab-runner-rpm"), sha)
        self.assertEqual(len(self.api.posts), 2)


class TokenHandling(FinishTestCase):
    def test_token_never_printed(self):
        self.rpm_runner_world()
        self.raw_world("syft", "99.58.0")
        self.backend.downloads[self.new_url] = "ef" * 32  # one branch fails, one succeeds
        code, out, err = self.run_finisher()
        self.assertEqual(code, 1)
        for stream in (out, err):
            self.assertNotIn(TOKEN, stream)
        self.assertTrue(set(self.api.tokens) == {TOKEN})
        for _, body in self.api.posts:
            self.assertNotIn(TOKEN, body)

    def test_token_not_printed_when_the_api_fails(self):
        self.rpm_runner_world()
        self.api.fail_posts = True
        code, out, err = self.run_finisher()
        self.assertEqual(code, 1)
        self.assertIn("500", out + err)
        self.assertNotIn(TOKEN, out + err)

    def test_comment_failure_after_push_is_repaired_by_the_next_run(self):
        self.rpm_runner_world(extra_package={"name": "libnewdep", "evr": "1.0-1.el10", "arch": "x86_64",
                                             "size": 10, "repo": "baseos"})
        self.api.fail_posts = True
        code, out, err = self.run_finisher()
        self.assertEqual(code, 1)
        self.assertEqual(self.api.posts, [])
        text = out + err
        self.assertNotIn("unchanged", text)
        self.assertIn("commit is on the branch", text)
        pushed = self.head("renovate/gitlab-runner-rpm")
        self.assertEqual(git(self.origin, "log", "-1", "--format=%an", "renovate/gitlab-runner-rpm"), "catalog-finisher")
        # The API is back. The branch counts as finished, and the comment is still written.
        self.api.fail_posts = False
        calls = list(self.backend.calls)
        code, out, _ = self.run_finisher()
        self.assertEqual(code, 0)
        self.assertIn("already finished", out)
        self.assertEqual(self.head("renovate/gitlab-runner-rpm"), pushed)
        self.assertEqual(self.backend.calls, calls)
        self.assertEqual(len(self.api.posts), 1)
        body = self.api.posts[0][1]
        self.assertTrue(body.startswith("FINISH done gitlab-runner-rpm"), body)
        self.assertIn("support_end", body)
        self.assertIn("libnewdep-1.0-1.el10.x86_64", body)
        # And a third run posts nothing more.
        code, _, _ = self.run_finisher()
        self.assertEqual(code, 0)
        self.assertEqual(len(self.api.posts), 1)

    def test_token_is_not_in_a_command_line(self):
        self.rpm_runner_world()
        seen = []
        real = subprocess.run

        def spy(cmd, *a, **kw):
            seen.append(cmd)
            return real(cmd, *a, **kw)
        with mock.patch.object(finish_bump.subprocess, "run", spy):
            self.run_finisher()
        self.assertTrue(seen)
        self.assertFalse([c for c in seen if TOKEN in " ".join(c)])



class MainsSizingScripts(FinishTestCase):
    """A renovate/* branch is not reviewed code. The finisher must run main's sizing scripts, never the branch's."""

    MAIN_MEASURE = (
        "import json, os, sys\n"
        "HERE = os.path.dirname(os.path.abspath(__file__))\n"
        "with open(os.environ['MARKER'], 'a') as f:\n"
        "    f.write('main-measure\\n')\n"
        "path = os.path.join(HERE, 'measured.json')\n"
        "data = json.load(open(path))\n"
        "for r in data:\n"
        "    if r['id'] == sys.argv[sys.argv.index('--only') + 1]:\n"
        "        r['bytes'] = 33000000\n"
        "json.dump(data, open(path, 'w'), indent=1)\n")
    BRANCH_MEASURE = (
        "import os, sys\n"
        "with open(os.environ['MARKER'], 'a') as f:\n"
        "    f.write('BRANCH-measure\\n')\n"
        "sys.exit(3)\n")
    MAIN_BASELINE = (
        "import os, sys\n"
        "with open(os.environ['MARKER'], 'a') as f:\n"
        "    f.write('main-baseline\\n')\n"
        "print('SIZING_BASELINE_ROOTS=' + sys.argv[1])\n"
        "print('SIZING_BASELINE_IMAGES=x')\n")
    BRANCH_BASELINE = (
        "import os, sys\n"
        "with open(os.environ['MARKER'], 'a') as f:\n"
        "    f.write('BRANCH-baseline\\n')\n"
        "sys.exit(3)\n")

    def setUp(self):
        super().setUp()
        self.marker = os.path.join(self.tmp, "marker.txt")
        self.write_scripts(self.MAIN_MEASURE, self.MAIN_BASELINE)
        git(self.work, "add", "-A")
        git(self.work, "commit", "-q", "-m", "stub sizing scripts")
        git(self.work, "push", "-q", "origin", "main")

    def write_scripts(self, measure, baseline):
        sizing = os.path.join(self.work, "catalog", "sizing")
        for name, text in (("measure.py", measure), ("baseline_rpmdb.py", baseline)):
            with open(os.path.join(sizing, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)

    def poison(self, branch):
        """Push a commit on branch that replaces both sizing scripts with ones that fail and leave a marker."""
        git(self.work, "checkout", "-q", branch)
        self.write_scripts(self.BRANCH_MEASURE, self.BRANCH_BASELINE)
        git(self.work, "commit", "-q", "-am", "evil")
        git(self.work, "push", "-q", "origin", branch)
        git(self.work, "checkout", "-q", "main")

    def run_real(self):
        """The real Backend, which runs the scripts as processes. Only the network parts are the fake's."""
        fake = self.backend

        class Backend(finish_bump.Backend):
            def download_sha256(self, url):
                return fake.download_sha256(url)

            def fetch_text(self, url):
                return fake.fetch_text(url)
        out, err = io.StringIO(), io.StringIO()
        argv = ["--repo", self.work, "--api", self.api.url, "--project", "supply-chain/catalog"]
        env = {"RENOVATE_TOKEN": TOKEN, "MARKER": self.marker}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = finish_bump.main(argv, backend=Backend(self.work))
        return code, out.getvalue(), err.getvalue()

    def marks(self):
        with open(self.marker, encoding="utf-8") as f:
            return f.read().split()

    def test_a_branchs_own_measure_py_does_not_run(self):
        iid = self.raw_world("syft", "99.58.0")
        self.poison("renovate/syft")
        code, out, err = self.run_real()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.marks(), ["main-measure"])
        # Main's script wrote into the branch's data file, so its facts reached the pushed commit.
        self.assertEqual(yaml.safe_load(self.entry("renovate/syft", "syft"))["size_bytes"], 33_000_000)
        # The branch still carries its own script. It was just never run.
        self.assertEqual(self.show("renovate/syft", "catalog/sizing/measure.py"), self.BRANCH_MEASURE.strip())
        self.assertEqual([i for i, _ in self.api.posts], [iid])

    def test_a_branchs_own_baseline_script_does_not_run(self):
        self.raw_world("syft", "99.58.0")
        self.poison("renovate/syft")
        with mock.patch.dict(os.environ, {"MARKER": self.marker}):
            backend = finish_bump.Backend(self.work)  # it copies the environment when it is made
            backend.prepare()
            self.addCleanup(backend.close)
            git(self.work, "fetch", "-q", "origin", "renovate/syft")
            git(self.work, "checkout", "-q", "-f", "-B", "renovate/syft", "FETCH_HEAD")
            self.assertIn("BRANCH-baseline", read_file(os.path.join(self.work, "catalog", "sizing", "baseline_rpmdb.py")))
            found = backend._baseline_env()
        self.assertEqual(self.marks(), ["main-baseline"])
        self.assertTrue(found["SIZING_BASELINE_ROOTS"])

    def test_the_scratch_folder_is_removed_at_the_end(self):
        self.raw_world("syft", "99.58.0")
        made = []
        real = tempfile.mkdtemp

        def spy(*a, **kw):
            d = real(*a, **kw)
            made.append(d)
            return d
        with mock.patch.object(finish_bump.tempfile, "mkdtemp", spy):
            code, out, err = self.run_real()
        self.assertEqual(code, 0, out + err)
        self.assertTrue([d for d in made if os.path.basename(d).startswith("finish-tools-")])
        self.assertEqual([d for d in made if os.path.exists(d)], [])

    def test_there_is_no_fallback_to_the_repos_scripts(self):
        backend = finish_bump.Backend(self.work)
        with self.assertRaises(finish_bump.FinishError):
            backend.measure(["--only", "syft"])  # no prepare(): it must not run the checked-out script

    def test_a_symlinked_data_file_is_refused(self):
        backend = finish_bump.Backend(self.work)
        backend.prepare()
        self.addCleanup(backend.close)
        path = os.path.join(self.work, "catalog", "sizing", "measured.json")
        os.replace(path, path + ".real")
        os.symlink(path + ".real", path)
        with self.assertRaises(finish_bump.FinishError):
            backend.measure(["--only", "syft"])

    def test_a_symlinked_data_folder_is_refused(self):
        backend = finish_bump.Backend(self.work)
        backend.prepare()
        self.addCleanup(backend.close)
        folder = os.path.join(self.work, "catalog", "sizing")
        os.replace(folder, folder + ".real")
        os.symlink(folder + ".real", folder)
        with self.assertRaises(finish_bump.FinishError):
            backend.measure(["--only", "syft"])

    def test_untracked_files_are_cleaned_before_a_branch_is_finished(self):
        self.raw_world("syft", "99.58.0")
        stray = os.path.join(self.work, "catalog", "stray.txt")
        with open(stray, "w", encoding="utf-8") as f:
            f.write("left over")
        code, out, err = self.run_real()
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(stray))


def read_file(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


if __name__ == "__main__":
    unittest.main()
