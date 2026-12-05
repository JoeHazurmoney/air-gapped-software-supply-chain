"""Renovate's config for the DMZ catalog, run against the real files (story P1-F1-S10, #203).

Renovate reads catalog/sizing/candidates.yaml and the runner NEVRAs in test_candidates.py through
regex managers in renovate.json. This test runs those regexes the way Renovate does and checks what
they find: the 13 in-scope entry ids, no out-of-scope ones, and one merge request (one group) per entry.

Renovate compiles every regex with RE2. RE2 has no lookahead, lookbehind or backreferences, so a test
refuses them here; the controller also runs renovate-config-validator in the Renovate image.
Python's `re` stands in for RE2 after one change: JS named groups `(?<n>` become `(?P<n>`.

renovate.json sits at the repo root in the DMZ catalog and at lab/seed/dmz-catalog/ in this repo.
The expected versions are never typed here. Every test reads them from candidates.yaml or test_candidates.py,
so a real bump (Renovate's whole job) does not break the suite. A second class runs every test on a bumped copy
of the two files to prove that.
Run: python -m unittest discover -s catalog/tools/tests
"""
import json
import os
import re
import sys
import tempfile
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
CATALOG = os.path.dirname(TOOLS)
ROOT = os.path.dirname(CATALOG)
sys.path.insert(0, TOOLS)
import check_closure as cc  # noqa: E402

CONFIG_PATHS = [os.path.join(ROOT, "renovate.json"), os.path.join(ROOT, "lab", "seed", "dmz-catalog", "renovate.json")]
CONFIG_PATH = next((p for p in CONFIG_PATHS if os.path.exists(p)), None)
# Where the file belongs in this checkout. Where lab/seed/dmz-catalog exists, a missing file is a failure.
SEED_DIR = os.path.join(ROOT, "lab", "seed", "dmz-catalog")
CANDIDATES = "catalog/sizing/candidates.yaml"
TEST_CANDIDATES = "catalog/tools/tests/test_candidates.py"

IN_SCOPE = {
    "gitlab-ee-image", "gitlab-runner-image", "almalinux-bootc-10.3", "renovate-image",
    "syft", "grype", "trivy", "ansible-community-general",
    "gitlab-ee-rpm", "gitlab-runner-rpm", "almalinux-10-baseos", "almalinux-10-crb", "epel-10",
}
OUT_OF_SCOPE = {
    "almalinux-10-appstream", "oc-mirror-client", "ocp-operators", "ocp-operators-docx-examples", "ocp-release",
    "snort3-community-rules", "grype-db", "clamav-db", "almalinux-10-baseos-snapshot", "epel-10-full-reposync",
}


def py_regex(js):
    """A Renovate (RE2, JS-style) pattern as a Python pattern."""
    return re.sub(r"\(\?<([A-Za-z_]\w*)>", r"(?P<\1>", js)


def file_pattern(p):
    assert p.startswith("/") and p.endswith("/"), f"managerFilePatterns {p!r} is not a /regex/"
    return re.compile(py_regex(p[1:-1]))


def render(template, values):
    """The {{{name}}} part of Handlebars, which is all the config uses."""
    return re.sub(r"\{\{\{(\w+)\}\}\}", lambda m: values[m.group(1)], template)


def find_deps(config, path, text):
    """Every dependency Renovate's custom regex managers would extract from one file."""
    deps = []
    for mgr in config.get("customManagers", []):
        assert mgr["customType"] == "regex"
        if not any(file_pattern(p).search(path) for p in mgr["managerFilePatterns"]):
            continue
        strings = [re.compile(py_regex(s)) for s in mgr["matchStrings"]]
        if mgr.get("matchStringsStrategy") == "recursive":
            spans = [(text, 0)]
            for rx in strings[:-1]:
                spans = [(m.group(0), base + m.start()) for t, base in spans for m in rx.finditer(t)]
            hits = [(m, base) for t, base in spans for m in strings[-1].finditer(t)]
        else:
            assert mgr.get("matchStringsStrategy") in (None, "any"), "only any and recursive are emulated"
            hits = [(m, 0) for rx in strings for m in rx.finditer(text)]
        for m, base in hits:
            groups = {k: v for k, v in m.groupdict().items() if v is not None}
            dep = dict(groups)
            if "depName" not in dep:
                dep["depName"] = render(mgr["depNameTemplate"], groups)
            dep.update(file=path, start=base + m.start(), match=m.group(0), manager=mgr, groups=groups,
                       datasource=mgr.get("datasourceTemplate") or groups.get("datasource"))
            deps.append(dep)
    return deps


def package_config(config, dep):
    """The packageRules that match a dep, merged in order (the last one wins, as in Renovate)."""
    merged = {}
    for rule in config.get("packageRules", []):
        names = rule.get("matchDepNames")
        sources = rule.get("matchDatasources")
        assert names or sources, "a rule must say what it matches"
        if names and dep["depName"] not in names:
            continue
        if sources and dep["datasource"] not in sources:
            continue
        merged.update({k: v for k, v in rule.items() if not k.startswith("match")})
    return merged


def entry_id_at(text, pos):
    """The candidate id (`- id: x`) whose block holds this offset, or None."""
    last = None
    for m in re.finditer(r"^\s*- id: (\S+)", text[:pos], re.M):
        last = m.group(1)
    return last


def nevra_parts(nevra):
    """name-version-release.arch -> (name, "version-release", arch), split from the right like RPM does."""
    name, _epoch, version, release, arch = cc.parse_nevra(nevra)
    return name, f"{version}-{release}", arch


def split_ref(ref):
    """registry/name:tag -> (registry/name, tag)."""
    name, tag = ref.rsplit(":", 1)
    return name, tag


def bump(value, delta):
    """A different version of the same shape: the last number of the first x.y.z (or x.y) moves by delta, and a
    trailing 8-digit build date moves by one day. Used to fake a Renovate bump."""
    if re.search(r"\d{8}$", value):
        return value[:-8] + str(int(value[-8:]) + 1)
    m = re.search(r"(\d+\.\d+\.)(\d+)", value) or re.search(r"(\d+\.)(\d+)", value)  # x.y.z, else x.y
    assert m, f"no version number in {value!r}"
    return value[:m.start()] + m.group(1) + str(int(m.group(2)) + delta) + value[m.end():]


@unittest.skipUnless(CONFIG_PATH or os.path.isdir(SEED_DIR), "renovate.json is not in this copy of catalog/")
class RenovateConfigTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if CONFIG_PATH is None:
            raise AssertionError("renovate.json is missing from lab/seed/dmz-catalog/")
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cls.config = json.load(f)
        cls.cand_text, cls.test_text = cls.read_sources()
        cls.cand = yaml.safe_load(cls.cand_text)
        cls.cand_deps = find_deps(cls.config, CANDIDATES, cls.cand_text)
        cls.test_deps = find_deps(cls.config, TEST_CANDIDATES, cls.test_text)
        for d in cls.cand_deps + cls.test_deps:
            d["rule"] = package_config(cls.config, d)
            d["group"] = d["rule"].get("groupName")

    @classmethod
    def read_sources(cls):
        """The text of the two files Renovate edits: candidates.yaml and test_candidates.py."""
        texts = []
        for rel in (CANDIDATES, TEST_CANDIDATES):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                texts.append(f.read())
        return texts

    def entry(self, section, entry_id):
        return next(c for c in self.cand[section] if c["id"] == entry_id)

    def picks(self, entry_id):
        """An rpm entry's packages as (name, "version-release", arch)."""
        return [nevra_parts(p) for p in self.entry("rpm", entry_id)["packages"]]

    def raw_version(self, entry_id):
        """The version in a release URL (.../download/v1.2.3/...), read without the regex under test."""
        return self.entry("raw", entry_id)["url"].split("/download/v", 1)[1].split("/", 1)[0]

    def groups(self, deps=None):
        deps = self.cand_deps + self.test_deps if deps is None else deps
        return {d["group"] for d in deps}

    def test_every_in_scope_id_has_a_dep(self):
        self.assertEqual(self.groups(), IN_SCOPE)
        self.assertEqual(len(IN_SCOPE), 13)

    def test_every_dep_has_a_group(self):
        for d in self.cand_deps + self.test_deps:
            self.assertIsNotNone(d["group"], f"no packageRule gives {d['depName']} a groupName")

    def test_out_of_scope_not_matched(self):
        self.assertFalse(self.groups() & OUT_OF_SCOPE)
        # The candidate that holds each dep must be in scope and active: this also catches a regex
        # that reaches an `enabled: false` item or the baseline images.
        disabled = {c["id"] for sect in ("rpm", "oci", "raw", "ocp") for c in self.cand.get(sect, [])
                    if c.get("enabled") is False}
        self.assertTrue(disabled, "candidates.yaml has no disabled entry to test against")
        for d in self.cand_deps:
            holder = entry_id_at(self.cand_text, d["start"])
            self.assertEqual(holder, d["group"], f"{d['match']!r} sits in {holder} but is grouped as {d['group']}")
            self.assertNotIn(holder, disabled)
            self.assertNotIn(holder, OUT_OF_SCOPE)

    def test_group_slug_is_entry_id(self):
        # With a group, Renovate names the branch from groupSlug: renovate/<slug>. The finisher reads the id from it.
        rules = [r for r in self.config["packageRules"] if "groupName" in r]
        self.assertEqual({r["groupName"] for r in rules}, IN_SCOPE)
        for r in rules:
            self.assertEqual(r.get("groupSlug"), r["groupName"], r)

    def test_rpm_name_split(self):
        rpm = [d for d in self.cand_deps if d["datasource"] == "rpm"]
        # The expected split comes from the catalog's own picks, cut with the RPM rules in check_closure.
        packages = self.entry("rpm", "gitlab-runner-rpm")["packages"]
        version = {name: ver for name, ver, _arch in map(nevra_parts, packages)}
        self.assertEqual(set(version), {"gitlab-runner", "gitlab-runner-helper-images"})
        helper_pick = next(p for p in packages if p.startswith("gitlab-runner-helper-images-"))
        helper = [d for d in rpm if d["match"] == helper_pick]
        self.assertEqual(len(helper), 1)
        self.assertEqual((helper[0]["depName"], helper[0]["currentValue"]),
                         ("gitlab-runner-helper-images", version["gitlab-runner-helper-images"]))
        runner = [d for d in rpm if d["depName"] == "gitlab-runner"]
        self.assertEqual([d["currentValue"] for d in runner], [version["gitlab-runner"]])
        # every pick in candidates.yaml (the active, exact ones) is one dep, split at the right dashes
        picks = set()
        for c in self.cand["rpm"]:
            if c.get("enabled") is not False:
                picks.update(p for p in c.get("packages", []) if cc.parse_nevra(p))
        found = {f"{d['depName']}-{d['currentValue']}.{d['groups']['arch']}" for d in rpm}
        self.assertEqual(found, picks)
        # a name with a digit and a dash inside it still splits from the right
        odd = find_deps(self.config, CANDIDATES, "    packages: [python3-dnf-plugin-4.7.0-2.el10_3.noarch, a-b-1.0-1.el10.x86_64]\n")
        self.assertEqual([(d["depName"], d["currentValue"]) for d in odd],
                         [("python3-dnf-plugin", "4.7.0-2.el10_3"), ("a-b", "1.0-1.el10")])

    def test_rpm_versions_with_a_release_suffix(self):
        ee = [d for d in self.cand_deps if d["depName"] == "gitlab-ee" and d["datasource"] == "rpm"]
        (_name, ee_version, _arch), = self.picks("gitlab-ee-rpm")
        self.assertIn(".", ee_version.split("-", 1)[1], "gitlab-ee's release has a suffix (ee.0.el10) to test")
        self.assertEqual([d["currentValue"] for d in ee], [ee_version])
        bare = find_deps(self.config, CANDIDATES, "    packages: [nginx]\n")
        self.assertEqual(bare, [], "a bare name has no version to bump")

    def test_bootc_only_newer_ref(self):
        # The catalog lists the older build first and the newer one last; only the last is a dep.
        older, newer = (split_ref(r) for r in self.entry("oci", "almalinux-bootc-10.3")["refs"])
        self.assertEqual(older[0], newer[0])
        self.assertNotEqual(older[1], newer[1])
        boot = [d for d in self.cand_deps if d["group"] == "almalinux-bootc-10.3"]
        self.assertEqual(len(boot), 1)
        self.assertEqual(boot[0]["depName"], "quay.io/almalinuxorg/almalinux-bootc")
        self.assertEqual(boot[0]["currentValue"], newer[1])
        self.assertEqual(boot[0]["datasource"], "docker")
        # the older ref and the baseline.images lines are not deps: nothing else holds a bootc tag
        for d in self.cand_deps:
            self.assertNotEqual(d["currentValue"], older[1])
        baseline_at = self.cand_text.index("\nbaseline:\n")
        rpm_at = self.cand_text.index("\nrpm:")
        for d in self.cand_deps:
            self.assertFalse(baseline_at <= d["start"] < rpm_at, f"{d['match']!r} is in the baseline block")
        # The pair is what makes the newer ref the one: a lone ref is not matched.
        lone = "oci:\n  - id: x\n    refs:\n      - quay.io/almalinuxorg/almalinux-bootc:10.3-20261117\n\nraw:\n"
        self.assertEqual(find_deps(self.config, CANDIDATES, lone), [])

    def test_runner_nevras_in_test_file(self):
        self.assertEqual(len(self.test_deps), 2)
        self.assertEqual({d["group"] for d in self.test_deps}, {"gitlab-runner-rpm"})
        # The NEVRAs are the quoted strings in test_runner_pair_is_exact, read here without Renovate's regex.
        quoted = re.findall(r'"(gitlab-runner[^"\s]*\.(?:x86_64|noarch))"', self.test_text)
        expected = {(name, ver) for name, ver, _arch in map(nevra_parts, quoted)}
        self.assertEqual(len(expected), 2)
        self.assertEqual({(d["depName"], d["currentValue"]) for d in self.test_deps}, expected)

    def test_the_two_runner_files_agree(self):
        in_cand = {(d["depName"], d["currentValue"]) for d in self.cand_deps if d["group"] == "gitlab-runner-rpm"}
        in_test = {(d["depName"], d["currentValue"]) for d in self.test_deps}
        self.assertEqual(in_cand, in_test)

    def test_no_automerge(self):
        self.assertIs(self.config["automerge"], False)
        self.assertEqual(self.config["gitIgnoredAuthors"], ["catalog-finisher@lab.invalid"])
        self.assertEqual(self.config["enabledManagers"], ["custom.regex"])
        self.assertEqual(self.config["prConcurrentLimit"], 5)
        self.assertEqual(self.config["labels"], ["renovate"])
        for r in self.config["packageRules"]:
            self.assertNotIn("automerge", r)

    def test_rpm_registries_are_the_entries_repodata(self):
        # The rpm datasource wants the folder that holds repomd.xml, so <repo_url>repodata/.
        for d in self.cand_deps + self.test_deps:
            if d["datasource"] != "rpm":
                continue
            entry = cc.load_catalog(os.path.join(CATALOG, "entries"))[d["group"]]
            url = entry["source"]["repo_url"]
            self.assertTrue(url.endswith("/"), url)
            self.assertEqual(d["rule"].get("registryUrls"), [url + "repodata/"], d["depName"])

    def test_every_dep_has_its_datasource_and_versioning(self):
        for d in self.cand_deps + self.test_deps:
            self.assertIn(d["datasource"], {"rpm", "docker", "github-releases", "galaxy-collection"}, d["match"])
            versioning = d["rule"].get("versioning") or d["manager"].get("versioningTemplate")
            self.assertTrue(versioning, f"{d['depName']}: no versioning, Renovate would guess semver-coerced")
            if d["datasource"] == "rpm":
                self.assertEqual(versioning, "rpm")

    def test_release_file_urls_rewrite_to_themselves(self):
        # The replacement template must give back the very text it matched when nothing changes, or a
        # bump would damage the line. Renovate would replace one copy of the version otherwise,
        # and a release URL holds it twice.
        seen = set()
        for d in self.cand_deps:
            tpl = d["manager"].get("autoReplaceStringTemplate")
            if not tpl:
                continue
            values = dict(d["groups"], depName=d["depName"], newValue=d["currentValue"])
            self.assertEqual(render(tpl, values), d["match"])
            # and with a new version, both copies move
            bumped = render(tpl, dict(values, newValue="9.9.9"))
            self.assertEqual(bumped.count("9.9.9"), 2, bumped)
            self.assertNotIn(d["currentValue"], bumped)
            seen.add(d["group"])
        self.assertEqual(seen, {"syft", "grype", "trivy"})

    def test_release_file_deps(self):
        got = {d["group"]: (d["depName"], d["currentValue"], d["datasource"])
               for d in self.cand_deps if d["datasource"] == "github-releases"}
        self.assertEqual(got, {
            "syft": ("anchore/syft", self.raw_version("syft"), "github-releases"),
            "grype": ("anchore/grype", self.raw_version("grype"), "github-releases"),
            "trivy": ("aquasecurity/trivy", self.raw_version("trivy"), "github-releases"),
        })
        for d in self.cand_deps:
            if d["datasource"] == "github-releases":
                # Tags are v1.2.3, the file text holds 1.2.3: the manager strips the v when it reads them.
                self.assertEqual(d["manager"]["extractVersionTemplate"], "^v(?<version>.+)$")

    def test_galaxy_dep(self):
        gal = [d for d in self.cand_deps if d["datasource"] == "galaxy-collection"]
        namespace, collection, version = self.entry("raw", "ansible-community-general")["galaxy"].split("/")
        self.assertEqual([(d["group"], d["depName"], d["currentValue"]) for d in gal],
                         [("ansible-community-general", f"{namespace}.{collection}", version)])
        self.assertEqual(gal[0]["depName"], "community.general")

    def test_image_deps(self):
        got = {d["group"]: (d["depName"], d["currentValue"]) for d in self.cand_deps if d["datasource"] == "docker"}
        names = {"gitlab-ee-image": "docker.io/gitlab/gitlab-ee", "gitlab-runner-image": "docker.io/gitlab/gitlab-runner",
                 "almalinux-bootc-10.3": "quay.io/almalinuxorg/almalinux-bootc", "renovate-image": "ghcr.io/renovatebot/renovate"}
        want = {}
        for entry_id, name in names.items():
            entry = self.entry("oci", entry_id)
            ref = entry["ref"] if "ref" in entry else entry["refs"][-1]  # bootc: the newer build is last
            self.assertEqual(split_ref(ref)[0], name)
            want[entry_id] = split_ref(ref)
        self.assertEqual(got, want)

    def test_image_versioning_accepts_the_pin_and_only_its_kind(self):
        def check(group, accepted, refused):
            rule = next(r for r in self.config["packageRules"] if r.get("groupName") == group)
            self.assertTrue(rule["versioning"].startswith("regex:"), group)
            rx = re.compile(py_regex(rule["versioning"][len("regex:"):]))
            for v in accepted:
                self.assertTrue(rx.match(v), f"{group}: {v} should be a version")
            for v in refused:
                self.assertFalse(rx.match(v), f"{group}: {v} should not be a version")
            return rx

        check("gitlab-ee-image", ["19.6.1-ee.0", "19.7.0-ee.1"], ["latest", "19.6.1-rc42.ee.0", "19.6.1-ce.0", "19.6.1"])
        check("gitlab-runner-image", ["v19.6.1", "v20.0.0"], ["latest", "v19.6.1-alpine", "alpine-v19.6.1", "19.6.1"])
        check("renovate-image", ["44.256.0", "45.0.1"], ["44", "44.256", "44.256.0-full", "latest"])
        boot = check("almalinux-bootc-10.3", ["10.3-20261121", "10.3-20261201"],
                     ["10.3", "10-kitten", "latest", "10.3-20261121-amd64"])
        # a new minor release (10.4) has its own compatibility value, so Renovate never proposes it
        self.assertEqual(boot.match("10.3-20261201").group("compatibility"), "10.3")
        self.assertEqual(boot.match("10.4-20270101").group("compatibility"), "10.4")

    def test_regexes_are_re2_safe(self):
        banned = [r"\(\?=", r"\(\?!", r"\(\?<=", r"\(\?<!", r"\\k<", r"\\[1-9]", r"\(\?P="]
        patterns = []
        for m in self.config["customManagers"]:
            patterns += m["matchStrings"] + m["managerFilePatterns"]
            patterns += [m["extractVersionTemplate"]] if "extractVersionTemplate" in m else []
        patterns += [r["versioning"] for r in self.config["packageRules"] if r.get("versioning", "").startswith("regex:")]
        for p in patterns:
            for b in banned:
                self.assertIsNone(re.search(b, p), f"{p!r} uses a feature RE2 doesn't have ({b})")
            body = p[len("regex:"):] if p.startswith("regex:") else p.strip("/") if p.startswith("/") else p
            re.compile(py_regex(body))

    def test_major_releases_get_their_own_mr(self):
        # A major release gets its own branch, renovate/major-<entry id>, so a reviewer who isn't ready for
        # it still gets the patches (#221). The finisher maps both branch names to the entry.
        self.assertIs(self.config["separateMajorMinor"], True)
        self.assertFalse(self.config.get("separateMultipleMajor", False),
                         "one major MR per entry: the finisher knows renovate/major-<id>, not major-<n>-<id>")


class BumpedCopyTest(RenovateConfigTest):
    """The same tests on a copy of the two files with every version moved, as a Renovate run would move them.

    If a test still pinned today's version, it would fail here. This is the guard for the live finding:
    real gitlab-ee 19.6.2 merge requests failed the catalog's own pipeline on a pinned version.
    The runner pair goes down one patch (when it can) and everything else goes up one.
    """

    @classmethod
    def read_sources(cls):
        original = super().read_sources()
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        with open(CONFIG_PATH, encoding="utf-8") as f:
            config = json.load(f)
        cls.changes = []
        texts = []
        for rel, text in zip((CANDIDATES, TEST_CANDIDATES), original):
            changes = []
            for d in find_deps(config, rel, text):
                group = package_config(config, d).get("groupName")
                value = d["currentValue"]
                down = group == "gitlab-runner-rpm" and not re.search(r"\.0-", value)
                new_value = bump(value, -1 if down else 1)
                changes.append((d["start"], d["match"], d["match"].replace(value, new_value)))
            for start, old, new in sorted(changes, reverse=True):
                assert text[start:start + len(old)] == old, old
                text = text[:start] + new + text[start + len(old):]
            cls.changes += [(rel, old, new) for _start, old, new in changes]
            # Write the copy to a temp folder and read it back, so the test sees a real file.
            copy = os.path.join(tmp.name, rel)
            os.makedirs(os.path.dirname(copy), exist_ok=True)
            with open(copy, "w", encoding="utf-8", newline="") as f:
                f.write(text)
            with open(copy, encoding="utf-8", newline="") as f:
                texts.append(f.read())
        return texts

    def test_the_bump_changed_every_dep(self):
        # Without this, a bump that silently missed a line would make the whole class pass for nothing.
        self.assertEqual(len(self.cand_deps) + len(self.test_deps), len(self.changes))
        self.assertGreaterEqual(len(self.changes), len(IN_SCOPE))  # at least one dep per in-scope entry
        for _rel, old, new in self.changes:
            self.assertNotEqual(old, new)
        # the cases the live run hit: gitlab-ee as an rpm and as an image
        kinds = {d["datasource"] for d in self.cand_deps if d["depName"].endswith("gitlab-ee")}
        self.assertEqual(kinds, {"rpm", "docker"})


if __name__ == "__main__":
    unittest.main()
