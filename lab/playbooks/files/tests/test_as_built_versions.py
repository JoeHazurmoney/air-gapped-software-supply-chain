"""Tests for as_built_versions.py. Run in the acquire-tools image on the PXE VM: run-tests.sh helpers.

The compare tests build their inputs here from made-up digests. The pins test reads the real files.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "as_built_versions.py")
LAB = os.path.join(HERE, "..", "..", "..")
ALL_YML = os.path.join(LAB, "inventory", "group_vars", "all.yml")
FETCH_ROLES = os.path.join(LAB, "fetch-roles.sh")

OCI = "application/vnd.oci.image.manifest.v1+json"
OCI_INDEX = "application/vnd.oci.image.index.v1+json"
DOCKER_LIST = "application/vnd.docker.distribution.manifest.list.v2+json"
COMMIT = "a" * 40


def d(ch):
    """A made-up digest."""
    return "sha256:" + ch * 64


def run(args):
    p = subprocess.run([sys.executable, "-I", SCRIPT] + args, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE)
    return p.returncode, p.stdout.decode("utf-8").splitlines(), p.stderr.decode("utf-8")


def pin(repo, digest, built=False, tag=None):
    out = {"repo": repo, "digest": digest, "built": built}
    if tag:
        out["tag"] = tag
    return out


def row(host, name, image, digest="", user="root"):
    return {"host": host, "user": user, "name": name, "image": image, "image_digest": digest}


def slot(digest):
    return {"ref": "r", "digest": digest, "version": "1"}


def tag(status=200, digest=None, media_type=OCI, ref="10.77.0.10:5000/bootc/server:latest"):
    return {"ref": ref, "status": status, "digest": digest, "media_type": media_type}


class Compare(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name

    def compare(self, pins=None, running=None, bootc=None, reg_pins=None, tags=None):
        ver = os.path.join(self.root, "versions")
        os.makedirs(ver, exist_ok=True)
        docs = {"pins.json": {"images": pins or {}, "roles_commit": COMMIT},
                "running.json": running or [], "bootc.json": bootc or {},
                "registry.json": {"pins": reg_pins or {}, "tags": tags or {}}}
        for name, doc in docs.items():
            with open(os.path.join(ver, name), "w", encoding="utf-8", newline="\n") as fh:
                json.dump(doc, fh)
        rc, out, err = run(["compare", "--root", self.root])
        self.assertEqual((rc, err), (0, ""))
        return self.lines()

    def lines(self):
        return self.read("compare.txt").splitlines()

    def read(self, name):
        with open(os.path.join(self.root, "versions", name), encoding="utf-8", newline="") as fh:
            return fh.read()

    def statuses(self, lines):
        return [ln.split()[0] for ln in lines]

    def find(self, lines, status, name):
        found = [ln for ln in lines if ln.startswith(status + " ") and (" %s  " % name) in ln]
        self.assertEqual(len(found), 1, (status, name, lines))
        return found[0]

    def test_match_drift_unpinned_idle(self):
        pins = {"caddy": pin("caddy", d("1")), "nexus": pin("nexus3", d("2")),
                "unused": pin("gitlab-ce", d("3"))}
        running = [row("h1", "c-ok", "10.77.0.10:5000/bootstrap/caddy:2.11.9", d("1")),
                   row("h1", "c-old", "10.77.0.10:5000/bootstrap/nexus3:3.98.3", d("9")),
                   row("h2", "c-odd", "docker.io/library/redis:7", d("5"))]
        lines = self.compare(pins, running, reg_pins={k: {"status": 200} for k in pins})
        self.assertIn("MATCH       h1             c-ok  digest %s" % d("1"), lines)
        self.assertIn("DRIFT       h1             c-old  running %s pinned %s" % (d("9"), d("2")), lines)
        self.assertIn("UNPINNED    h2             c-odd  image docker.io/library/redis:7", lines)
        idle = self.find(lines, "IDLE", "gitlab-ce")
        self.assertIn("bootstrap_images.unused", idle)
        # A pin a container uses, even one that drifted, is not idle.
        self.assertEqual(self.statuses(lines).count("IDLE"), 1)

    def test_repo_ignores_registry_port_tag_and_digest(self):
        pins = {"caddy": pin("caddy", d("1"))}
        running = [row("h", "a", "10.77.0.10:5000/bootstrap/caddy@" + d("1")),
                   row("h", "b", "caddy:2", d("1")),
                   row("h", "c", "10.77.0.10:5000/bootstrap/caddy-other:1", d("1"))]
        lines = self.compare(pins, running)
        self.assertEqual(self.find(lines, "MATCH", "a").split()[0], "MATCH")
        self.assertTrue(self.find(lines, "MATCH", "b"))
        self.assertTrue(self.find(lines, "UNPINNED", "c"))

    def test_digest_in_ref_wins(self):
        pins = {"caddy": pin("caddy", d("1"))}
        # The ref's digest matches; the separate image_digest is different.
        same = row("h", "same", "10.77.0.10:5000/bootstrap/caddy@" + d("1"), d("7"))
        # The ref's digest differs; the separate image_digest would have matched.
        other = row("h", "other", "10.77.0.10:5000/bootstrap/caddy@" + d("8"), d("1"))
        lines = self.compare(pins, [same, other])
        self.assertIn("MATCH", self.find(lines, "MATCH", "same"))
        self.assertIn("running %s" % d("8"), self.find(lines, "DRIFT", "other"))

    def test_two_containers_one_pin(self):
        pins = {"caddy": pin("caddy", d("1"), tag="2.11.9")}
        running = [row("vet-store01", "caddy-nexus", "x/bootstrap/caddy@" + d("1")),
                   row("vet-store01", "caddy-intake", "x/bootstrap/caddy@" + d("1"))]
        lines = self.compare(pins, running, reg_pins={"caddy": {"status": 200}})
        self.find(lines, "MATCH", "caddy-nexus")
        self.find(lines, "MATCH", "caddy-intake")
        self.assertNotIn("IDLE", self.statuses(lines))

    def test_registry_in_and_missing(self):
        pins = {"caddy": pin("caddy", d("1"), tag="2.11.9"),
                "tools": pin("acquire-tools", d("2"), built=True),
                "gone": pin("gone-tools", d("3"), built=True),
                "unasked": pin("nexus3", d("4"))}
        reg = {"caddy": {"status": 200}, "tools": {"status": 200}, "gone": {"status": 404}}
        lines = self.compare(pins, reg_pins=reg)
        self.assertIn("bootstrap_images.caddy", self.find(lines, "IN-REGISTRY", "caddy"))
        # A built pin has no tag. Its registry status alone decides.
        self.assertIn("bootstrap_built_images.tools", self.find(lines, "IN-REGISTRY", "acquire-tools"))
        self.assertIn("registry status 404", self.find(lines, "MISSING", "gone-tools"))
        # No answer at all is not a 200.
        self.assertIn("registry status none", self.find(lines, "MISSING", "nexus3"))

    def test_bootc_current_behind_staged(self):
        bootc = {"h-cur": {"booted": slot(d("1")), "staged": None, "rollback": None},
                 "h-old": {"booted": slot(d("1")), "staged": slot(d("3")), "rollback": None}}
        tags = {"h-cur": tag(digest=d("1")), "h-old": tag(digest=d("2"))}
        lines = self.compare(bootc=bootc, tags=tags)
        self.assertEqual([s for s in self.statuses(lines) if s != "ROLES"],
                         ["BEHIND", "CURRENT", "STAGED"])
        current = [ln for ln in lines if ln.startswith("CURRENT")][0]
        self.assertIn("h-cur", current)
        self.assertIn("booted %s" % d("1"), current)
        behind = [ln for ln in lines if ln.startswith("BEHIND")][0]
        self.assertIn("h-old", behind)
        self.assertIn("booted %s tag %s" % (d("1"), d("2")), behind)
        staged = [ln for ln in lines if ln.startswith("STAGED")][0]
        self.assertIn("h-old", staged)
        self.assertIn(d("3"), staged)

    def test_bootc_unchecked_index_or_404(self):
        slots = {"booted": slot(d("1")), "staged": None, "rollback": None}
        bootc = {"h-404": slots, "h-oci-idx": slots, "h-list": slots, "h-none": slots}
        tags = {"h-404": tag(status=404), "h-oci-idx": tag(digest=d("1"), media_type=OCI_INDEX),
                "h-list": tag(digest=d("1"), media_type=DOCKER_LIST)}
        lines = self.compare(bootc=bootc, tags=tags)
        unchecked = {ln.split()[1]: ln for ln in lines if ln.startswith("UNCHECKED")}
        self.assertEqual(sorted(unchecked), ["h-404", "h-list", "h-none", "h-oci-idx"])
        self.assertIn("registry status 404", unchecked["h-404"])
        self.assertIn("is an index", unchecked["h-oci-idx"])
        self.assertIn(DOCKER_LIST, unchecked["h-list"])
        self.assertIn("no registry answer", unchecked["h-none"])
        # Even with equal digests, an index tag is not called CURRENT.
        self.assertNotIn("CURRENT", self.statuses(lines))

    def test_roles_line(self):
        lines = self.compare()
        self.assertEqual(lines, ["ROLES       fetch-roles.sh bootc-airgap  " + COMMIT])

    def test_rc_only_for_drift_or_missing(self):
        pins = {"caddy": pin("caddy", d("1"))}
        ok_reg = {"caddy": {"status": 200}}
        good = [row("h", "c", "x/caddy@" + d("1"))]
        # MATCH, IN-REGISTRY, CURRENT: 0.
        self.compare(pins, good, {"h": {"booted": slot(d("1")), "staged": slot(d("2"))}}, ok_reg,
                     {"h": tag(digest=d("1"))})
        self.assertEqual(self.read("compare.rc"), "0\n")
        # IDLE, UNPINNED, BEHIND, UNCHECKED: still 0.
        self.compare(pins, [row("h", "r", "x/redis:7")], {"h": {"booted": slot(d("1"))},
                                                          "h2": {"booted": slot(d("1"))}},
                     ok_reg, {"h": tag(digest=d("2")), "h2": tag(status=404)})
        self.assertEqual(self.read("compare.rc"), "0\n")
        # DRIFT: 1.
        self.compare(pins, [row("h", "c", "x/caddy@" + d("9"))], reg_pins=ok_reg)
        self.assertEqual(self.read("compare.rc"), "1\n")
        # MISSING: 1.
        self.compare(pins, good, reg_pins={"caddy": {"status": 404}})
        self.assertEqual(self.read("compare.rc"), "1\n")

    def test_compare_sorted_and_stable(self):
        pins = {"b": pin("b", d("2")), "a": pin("a", d("1"), built=True)}
        running = [row("z", "c2", "x/b@" + d("2")), row("a", "c1", "x/a@" + d("9")),
                   row("a", "c0", "x/other:1")]
        bootc = {"h2": {"booted": slot(d("1")), "staged": None}, "h1": {"booted": slot(d("1"))}}
        tags = {"h1": tag(digest=d("1")), "h2": tag(digest=d("2"))}
        reg = {"a": {"status": 200}, "b": {"status": 404}}
        first = self.compare(pins, running, bootc, reg, tags)
        with open(os.path.join(self.root, "versions", "compare.txt"), "rb") as fh:
            one = fh.read()
        self.compare(pins, running, bootc, reg, tags)
        with open(os.path.join(self.root, "versions", "compare.txt"), "rb") as fh:
            two = fh.read()
        self.assertEqual(one, two)
        self.assertEqual(first, sorted(first))
        self.assertNotIn(b"\r", one)
        self.assertTrue(one.endswith(b"\n"))

    def test_bad_input_exits_2_and_writes_nothing(self):
        os.makedirs(os.path.join(self.root, "versions"))
        rc, out, err = run(["compare", "--root", self.root])
        self.assertEqual(rc, 2)
        self.assertIn("as_built_versions:", err)
        self.assertFalse(os.path.exists(os.path.join(self.root, "versions", "compare.txt")))


class Pins(unittest.TestCase):
    def test_pins_reads_real_all_yml(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "pins.json")
            rc, _printed, err = run(["pins", "--all-yml", ALL_YML, "--fetch-roles", FETCH_ROLES,
                                     "--out", out])
            self.assertEqual((rc, err), (0, ""))
            with open(out, encoding="utf-8") as fh:
                doc = json.load(fh)
        with open(ALL_YML, encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        built_keys = set(data["bootstrap_built_images"])
        want = set(data["bootstrap_images"]) | built_keys
        self.assertEqual(len(want), len(data["bootstrap_images"]) + len(built_keys))
        self.assertEqual(set(doc["images"]), want)
        self.assertGreaterEqual(len(want), 13)
        for key, img in doc["images"].items():
            self.assertRegex(img["digest"], r"^sha256:[0-9a-f]{64}$", key)
            self.assertEqual(img["built"], key in built_keys, key)
            self.assertEqual("tag" in img, not img["built"], key)
        self.assertRegex(doc["roles_commit"], r"^[0-9a-f]{40}$")

    def test_pins_roles_commit_is_the_fetch_roles_ref(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "pins.json")
            run(["pins", "--all-yml", ALL_YML, "--fetch-roles", FETCH_ROLES, "--out", out])
            with open(out, encoding="utf-8") as fh:
                got = json.load(fh)["roles_commit"]
        with open(FETCH_ROLES, encoding="utf-8") as fh:
            want = re.search(r"^BOOTC_AIRGAP_REF=(\S+)$", fh.read(), re.MULTILINE).group(1)
        self.assertEqual(got, want)

    def test_pins_bad_input_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "roles.sh")
            with open(bad, "w", encoding="utf-8") as fh:
                fh.write("BOOTC_AIRGAP_REF=notahash\n")
            out = os.path.join(tmp, "pins.json")
            rc, _printed, err = run(["pins", "--all-yml", ALL_YML, "--fetch-roles", bad,
                                     "--out", out])
            self.assertEqual(rc, 2)
            self.assertIn("BOOTC_AIRGAP_REF", err)
            self.assertFalse(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
