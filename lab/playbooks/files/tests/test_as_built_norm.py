"""Tests for as_built_norm.py. Run in the acquire-tools image on the PXE VM: run-tests.sh helpers.

The fixtures hold made-up values shaped like the live answers. Fake passwords are built at run time.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "as_built_norm.py")
FIX = os.path.join(HERE, "fixtures", "as_built")
NEXUS = os.path.join(FIX, "nexus")


def fix(name):
    return os.path.join(FIX, name)


def run(args):
    """Run the real CLI as the play does: python3 -I. Returns (rc, printed paths, stderr)."""
    p = subprocess.run([sys.executable, "-I", SCRIPT] + args, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE)
    out = p.stdout.decode("utf-8")
    return p.returncode, out.splitlines(), p.stderr.decode("utf-8")


def walk(root):
    """Every file under root, as {relative path: bytes}."""
    found = {}
    for base, _dirs, names in os.walk(root):
        for n in names:
            full = os.path.join(base, n)
            with open(full, "rb") as fh:
                found[os.path.relpath(full, root).replace(os.sep, "/")] = fh.read()
    return found


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="norm-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def out(self, name="out"):
        return os.path.join(self.tmp, name)

    def go(self, args, out=None):
        out = out or self.out()
        rc, paths, err = run(args + ["--out-root", out])
        self.assertEqual(rc, 0, err)
        return paths, out

    def read(self, root, rel):
        with open(os.path.join(root, *rel.split("/")), encoding="utf-8") as fh:
            return fh.read()

    def jread(self, root, rel):
        return json.loads(self.read(root, rel))

    def nexus_copy(self):
        dst = os.path.join(self.tmp, "nexus-in")
        shutil.copytree(NEXUS, dst)
        return dst

    def set_answer(self, folder, name, obj):
        with open(os.path.join(folder, name + ".json"), "w", encoding="utf-8") as fh:
            json.dump(obj, fh)


class NexusTests(Base):
    def nexus(self, folder=NEXUS, store="vet-store01"):
        return self.go(["nexus", folder, "--store", store])

    def test_nexus_lists_sorted_by_name(self):
        _paths, out = self.nexus()
        repos = self.jread(out, "nexus/vet-store01/repositories.json")
        self.assertEqual([r["name"] for r in repos], ["alpha-docker", "zeta-raw"])
        stores = self.jread(out, "nexus/vet-store01/blobstores.json")
        self.assertEqual([s["name"] for s in stores], ["default", "zeta"])
        users = self.jread(out, "nexus/vet-store01/users.json")
        self.assertEqual([u["userId"] for u in users], ["admin", "svc-two"])
        # An ordered list of names stays in the order Nexus gave it.
        self.assertEqual(self.jread(out, "nexus/vet-store01/realms.json"),
                         ["NexusAuthenticatingRealm", "DockerToken"])
        # A role's privileges are a set, so they are sorted.
        roles = self.jread(out, "nexus/vet-store01/roles.json")
        custom = [r for r in roles if r["name"] == "sc-custom"][0]
        self.assertEqual(custom["privileges"], ["priv-a", "priv-b"])

    def test_sort_falls_back_to_id_then_json_text(self):
        folder = self.nexus_copy()
        self.set_answer(folder, "repositories", [
            {"id": "b", "x": 1}, {"id": "a", "x": 2}, {"x": 9}, {"x": 3}])
        _p, out = self.nexus(folder)
        got = self.jread(out, "nexus/vet-store01/repositories.json")
        self.assertEqual(got, [{"x": 3}, {"x": 9}, {"id": "a", "x": 2}, {"id": "b", "x": 1}])

    def test_nexus_volatile_split(self):
        paths, out = self.nexus()
        base = "nexus/vet-store01/"
        stores = self.jread(out, base + "blobstores.json")
        for s in stores:
            for k in ("blobCount", "totalSizeInBytes", "availableSpaceInBytes", "unavailable"):
                self.assertNotIn(k, s)
            self.assertEqual(s["type"], "File")
        m = self.jread(out, "measured/" + base + "blobstores.json")
        self.assertEqual(m, [
            {"name": "default", "blobCount": 7, "totalSizeInBytes": 2048,
             "availableSpaceInBytes": 888888, "unavailable": False},
            {"name": "zeta", "blobCount": 12, "totalSizeInBytes": 4096,
             "availableSpaceInBytes": 999999, "unavailable": False}])
        tasks = self.jread(out, base + "tasks.json")
        for t in tasks:
            for k in ("lastRun", "nextRun", "lastRunResult", "currentState", "message"):
                self.assertNotIn(k, t)
        mt = self.jread(out, "measured/" + base + "tasks.json")
        self.assertEqual([t["name"] for t in mt], ["aa-cleanup", "zz-compact"])
        self.assertEqual(mt[0], {"name": "aa-cleanup", "currentState": "RUNNING",
                                 "lastRun": "2026-11-29T03:00:00.000Z", "lastRunResult": "OK",
                                 "nextRun": "2026-12-01T03:00:00.000Z", "message": "working"})
        self.assertIn("measured/" + base + "tasks.json", paths)
        # The blob store detail has no volatile key. It is saved as it is.
        self.assertEqual(self.jread(out, base + "blobstore-default.json"),
                         {"path": "default", "softQuota": None})

    def test_password_keys_dropped_any_depth(self):
        folder = self.nexus_copy()
        fake = "fake-" + "x" * 6
        self.set_answer(folder, "anonymous", {
            "enabled": False, "password": fake, "Password": fake,
            "nested": {"userPassword": fake, "keep": 1, "deeper": [{"PASSWORD_hint": fake, "ok": True}]}})
        _p, out = self.nexus(folder)
        text = self.read(out, "nexus/vet-store01/anonymous.json")
        self.assertNotIn(fake, text)
        self.assertEqual(json.loads(text), {"enabled": False, "nested": {"keep": 1, "deeper": [{"ok": True}]}})

    def test_privileges_custom_only_with_count(self):
        _p, out = self.nexus()
        base = "nexus/vet-store01/"
        kept = self.jread(out, base + "privileges.json")
        # Custom roles name priv-a, priv-b and priv-c. Every privilege here is readOnly, as live.
        self.assertEqual([p["name"] for p in kept], ["priv-a", "priv-b", "priv-c"])
        self.assertTrue(all(p["readOnly"] for p in kept))
        self.assertEqual(self.read(out, base + "privileges-builtin-count.txt"), "2\n")

    def test_privileges_need_roles(self):
        folder = self.nexus_copy()
        os.remove(os.path.join(folder, "roles.status"))
        rc, _paths, err = run(["nexus", folder, "--store", "s1", "--out-root", self.out()])
        self.assertEqual(rc, 2)
        self.assertIn("roles", err)
        self.assertFalse(os.path.exists(self.out()))

    def test_user_personal_keys_dropped(self):
        _p, out = self.nexus()
        text = self.read(out, "nexus/vet-store01/users.json")
        for k in ("emailAddress", "firstName", "lastName", "example.invalid"):
            self.assertNotIn(k, text)
        self.assertEqual(self.jread(out, "nexus/vet-store01/users.json")[0]["userId"], "admin")

    def test_nexus_tasks_items_wrapper(self):
        _p, out = self.nexus()
        tasks = self.jread(out, "nexus/vet-store01/tasks.json")
        self.assertIsInstance(tasks, list)
        self.assertEqual([t["name"] for t in tasks], ["aa-cleanup", "zz-compact"])
        self.assertNotIn("continuationToken", self.read(out, "nexus/vet-store01/tasks.json"))

    def test_nexus_404_kept_as_status(self):
        paths, out = self.nexus()
        base = "nexus/vet-store01/"
        self.assertEqual(self.read(out, base + "cleanup-policies.status"), "404\n")
        self.assertFalse(os.path.exists(os.path.join(out, *(base + "cleanup-policies.json").split("/"))))
        self.assertNotIn(base + "cleanup-policies.json", paths)
        self.assertEqual(self.read(out, base + "repositories.status"), "200\n")

    def test_nexus_bad_input_writes_nothing(self):
        folder = self.nexus_copy()
        with open(os.path.join(folder, "users.json"), "w") as fh:
            fh.write("{not json")
        rc, paths, err = run(["nexus", folder, "--store", "s1", "--out-root", self.out()])
        self.assertEqual(rc, 2)
        self.assertEqual(paths, [])
        self.assertIn("users", err)
        self.assertFalse(os.path.exists(self.out()))

    def test_email_addresses_dropped_everywhere(self):
        # alertEmail is in the tasks fixture. No output file may hold any address.
        _p, out = self.nexus()
        for rel, raw in walk(out).items():
            self.assertNotIn(b"@example.invalid", raw, rel)
            self.assertNotIn(b"alertEmail", raw, rel)
        names = [t["name"] for t in self.jread(out, "nexus/vet-store01/tasks.json")]
        self.assertEqual(names, ["aa-cleanup", "zz-compact"])

    def test_any_key_with_an_email_value_is_dropped(self):
        folder = self.nexus_copy()
        addr = "someone@example.invalid"
        digest_ref = "registry.example:5000/x/y@sha256:" + "5" * 64
        self.set_answer(folder, "anonymous", {
            "notify": addr, "ALERTEMAIL": addr, "image": digest_ref, "note": "mail " + addr,
            "nested": {"contact": addr, "list": [{"owner": addr, "ok": 1}, addr, "plain"]}})
        _p, out = self.nexus(folder)
        got = self.jread(out, "nexus/vet-store01/anonymous.json")
        self.assertEqual(got["nested"], {"list": [{"ok": 1}, "plain"]})
        self.assertEqual(got["image"], digest_ref)
        self.assertNotIn("notify", got)
        self.assertNotIn("ALERTEMAIL", got)
        # Only a value that is a whole address is dropped. Free text is the redactor's and S1's job.
        self.assertIn("note", got)

    def test_wrong_shape_exits_2_and_writes_nothing(self):
        folder = self.nexus_copy()
        self.set_answer(folder, "roles", {"not": "a list"})
        rc, _paths, err = run(["nexus", folder, "--store", "s1", "--out-root", self.out()])
        self.assertEqual(rc, 2)
        self.assertIn("unexpected shape", err)
        self.assertFalse(os.path.exists(self.out()))

    def test_store_name_is_checked(self):
        rc, _paths, err = run(["nexus", NEXUS, "--store", "../x", "--out-root", self.out()])
        self.assertEqual(rc, 2)
        self.assertIn("--store", err)


class MeasuredTests(Base):
    def test_ports_drop_pids_and_dedupe(self):
        paths, out = self.go(["ports", fix("ss-tlnu.txt"), "--host", "h1"])
        self.assertEqual(paths, ["measured/h1/ports.txt"])
        self.assertEqual(self.read(out, "measured/h1/ports.txt"), "\n".join([
            "tcp 0.0.0.0:22 sshd",
            "tcp 0.0.0.0:443 caddy",
            "tcp 127.0.0.1:8081 helper,java",
            "tcp [::]:22 sshd",
            "udp 0.0.0.0:68 -",
            "udp 127.0.0.53%lo:53 systemd-resolve",
        ]) + "\n")
        self.assertNotIn("pid", self.read(out, "measured/h1/ports.txt"))

    def test_ports_need_the_protocol_column(self):
        bad = os.path.join(self.tmp, "ss.txt")
        with open(bad, "w") as fh:
            fh.write('LISTEN 0 4096 0.0.0.0:22 0.0.0.0:* users:(("sshd",pid=1,fd=3))\n')
        rc, _p, err = run(["ports", bad, "--host", "h1", "--out-root", self.out()])
        self.assertEqual(rc, 2)
        self.assertIn("ss -Htlnu", err)

    def test_disk_filters_pseudo_filesystems(self):
        _p, out = self.go(["disk", fix("df.txt"), "--host", "h1"])
        self.assertEqual(self.read(out, "measured/h1/disk.txt"), "\n".join([
            "/ xfs 53660876800 4096000000 49564876800",
            "/boot xfs 1063256064 300000000 763256064",
            "/var xfs 21474836480 1073741824 20401094656",
        ]) + "\n")

    def test_meminfo_three_keys(self):
        _p, out = self.go(["meminfo", fix("meminfo.txt"), "--host", "h1"])
        self.assertEqual(self.read(out, "measured/h1/memory.txt"),
                         "MemTotal 8123456 kB\nMemAvailable 6543210 kB\nSwapTotal 524288 kB\n")

    def test_meminfo_missing_key_fails(self):
        bad = os.path.join(self.tmp, "mem.txt")
        with open(bad, "w") as fh:
            fh.write("MemTotal: 1 kB\n")
        rc, _p, err = run(["meminfo", bad, "--host", "h1", "--out-root", self.out()])
        self.assertEqual(rc, 2)
        self.assertIn("MemAvailable", err)

    def test_podman_stats_sorted_by_name(self):
        _p, out = self.go(["podman-stats", fix("podman-stats.json"), "--host", "h1"])
        self.assertEqual(self.read(out, "measured/h1/containers-mem.txt"),
                         "caddy-nexus 24.6MB / 8.3GB\nnexus 1.5GB / 8.3GB\n")


class VersionsTests(Base):
    def containers(self, src, host, user, out):
        return self.go(["containers", fix(src), "--host", host, "--user", user], out)

    def test_containers_repeat_replaces(self):
        out = self.out()
        paths, _ = self.containers("inspect-root.json", "h1", "root", out)
        self.assertEqual(paths, [".raw/versions/containers-h1-root.json"])
        rows = self.jread(out, paths[0])
        self.assertEqual([r["name"] for r in rows], ["caddy-nexus", "nexus"])
        self.assertEqual(set(rows[0]), {"host", "user", "name", "image", "image_digest"})
        self.assertEqual(rows[1]["image_digest"], "sha256:" + "1" * 64)
        self.assertEqual(rows[1]["host"], "h1")
        self.assertEqual(rows[1]["user"], "root")
        # The same host and user again, with other content: the file is replaced, not appended to.
        self.containers("inspect-runner.json", "h1", "root", out)
        rows = self.jread(out, paths[0])
        self.assertEqual([r["name"] for r in rows], ["gitlab-runner"])
        # A different user goes to its own file.
        self.containers("inspect-runner.json", "h1", "gitlab-runner", out)
        self.assertEqual(sorted(walk(out)), [".raw/versions/containers-h1-gitlab-runner.json",
                                             ".raw/versions/containers-h1-root.json"])

    def test_containers_digest_falls_back_to_image_name(self):
        src = os.path.join(self.tmp, "i.json")
        with open(src, "w") as fh:
            json.dump([{"Name": "c", "ImageName": "r.example/x@sha256:" + "4" * 64}], fh)
        out = self.out()
        self.go(["containers", src, "--host", "h1", "--user", "root"], out)
        rows = self.jread(out, ".raw/versions/containers-h1-root.json")
        self.assertEqual(rows[0]["image_digest"], "sha256:" + "4" * 64)

    def test_containers_need_host_and_user(self):
        rc, _p, err = run(["containers", fix("inspect-root.json"), "--host", "h1", "--out-root", self.out()])
        self.assertEqual(rc, 2)
        self.assertIn("--user", err)

    def build_raw(self):
        out = self.out()
        self.containers("inspect-root.json", "h2", "root", out)
        self.containers("inspect-runner.json", "h1", "gitlab-runner", out)
        self.containers("inspect-runner.json", "h1", "root", out)
        self.go(["bootc", fix("bootc-status.json"), "--host", "h2"], out)
        self.go(["bootc", fix("bootc-status.json"), "--host", "h1"], out)
        return out

    def test_aggregate_sorted(self):
        out = self.build_raw()
        paths, _ = self.go(["aggregate", os.path.join(out, ".raw", "versions")], out)
        self.assertEqual(paths, ["versions/bootc.json", "versions/running.json"])
        rows = self.jread(out, "versions/running.json")
        self.assertEqual([(r["host"], r["user"], r["name"]) for r in rows], [
            ("h1", "gitlab-runner", "gitlab-runner"), ("h1", "root", "gitlab-runner"),
            ("h2", "root", "caddy-nexus"), ("h2", "root", "nexus")])
        self.assertEqual(sorted(self.jread(out, "versions/bootc.json")), ["h1", "h2"])

    def test_aggregate_does_not_need_bootc_hosts(self):
        out = self.out()
        self.containers("inspect-root.json", "h1", "root", out)
        self.go(["aggregate", os.path.join(out, ".raw", "versions")], out)
        self.assertEqual(self.jread(out, "versions/bootc.json"), {})

    def test_bootc_booted_staged_rollback(self):
        paths, out = self.go(["bootc", fix("bootc-status.json"), "--host", "h1"])
        self.assertEqual(paths, [".raw/versions/bootc-h1.json"])
        got = self.jread(out, paths[0])
        ref = "registry.example:5000/bootc/server:stable"
        self.assertEqual(got, {
            "booted": {"ref": ref, "digest": "sha256:" + "a" * 64, "version": "10.2-lab.1.1"},
            "staged": None,
            "rollback": {"ref": ref, "digest": "sha256:" + "b" * 64, "version": "10.2-lab.1.0"}})

    def test_bootc_accepts_the_status_object_alone(self):
        with open(fix("bootc-status.json"), encoding="utf-8") as fh:
            inner = json.load(fh)["status"]
        src = os.path.join(self.tmp, "inner.json")
        with open(src, "w") as fh:
            json.dump(inner, fh)
        _p, out = self.go(["bootc", src, "--host", "h1"])
        self.assertEqual(self.jread(out, ".raw/versions/bootc-h1.json")["staged"], None)
        self.assertEqual(self.jread(out, ".raw/versions/bootc-h1.json")["booted"]["version"], "10.2-lab.1.1")


class HypervTests(Base):
    def test_hyperv_split_and_sorted(self):
        paths, out = self.go(["hyperv", fix("hyperv-raw.json")])
        self.assertEqual(paths, ["hyperv/switches.json", "hyperv/vms.json", "measured/hyperv.json"])
        vms = self.jread(out, "hyperv/vms.json")
        self.assertEqual([v["Name"] for v in vms], ["vm-a", "vm-b"])
        for vm in vms:
            for k in ("State", "MemoryAssigned", "Uptime", "Status", "CPUUsage"):
                self.assertNotIn(k, vm)
            for d in vm["Disks"]:
                self.assertNotIn("FileSize", d)
        b = vms[1]
        self.assertEqual([d["ControllerLocation"] for d in b["Disks"]], [0, 1])
        self.assertEqual([n["Name"] for n in b["NetworkAdapters"]], ["nic-a", "nic-b"])
        # A boot order is ordered, so it is kept as given.
        self.assertEqual(b["Firmware"]["BootOrder"], ["Disk:%USERPROFILE%\\vm-b.vhdx", "Network:lab"])
        self.assertEqual([s["Name"] for s in self.jread(out, "hyperv/switches.json")], ["external", "lab"])
        m = self.jread(out, "measured/hyperv.json")
        self.assertEqual(sorted(m), ["vm-a", "vm-b"])
        self.assertEqual(m["vm-b"]["State"], "Running")
        self.assertEqual(m["vm-b"]["MemoryAssigned"], 4294967296)
        self.assertEqual([(d["ControllerLocation"], d["FileSize"]) for d in m["vm-b"]["Disks"]],
                         [(0, 222), (1, 111)])
        self.assertEqual(m["vm-a"]["Uptime"], 0)

    def test_hyperv_needs_the_two_lists(self):
        src = os.path.join(self.tmp, "h.json")
        with open(src, "w") as fh:
            json.dump({"vms": []}, fh)
        rc, _p, err = run(["hyperv", src, "--out-root", self.out()])
        self.assertEqual(rc, 2)
        self.assertIn("switches", err)


class StabilityTests(Base):
    # One call per sub, as the play makes them.
    CALLS = [
        ["nexus", NEXUS, "--store", "vet-store01"],
        ["ports", fix("ss-tlnu.txt"), "--host", "h1"],
        ["disk", fix("df.txt"), "--host", "h1"],
        ["meminfo", fix("meminfo.txt"), "--host", "h1"],
        ["podman-stats", fix("podman-stats.json"), "--host", "h1"],
        ["containers", fix("inspect-root.json"), "--host", "h1", "--user", "root"],
        ["bootc", fix("bootc-status.json"), "--host", "h1"],
        ["hyperv", fix("hyperv-raw.json")],
    ]

    def test_same_input_same_bytes(self):
        for call in self.CALLS:
            a, b = self.out("a-" + call[0]), self.out("b-" + call[0])
            pa, _ = self.go(call, a)
            pb, _ = self.go(call, b)
            self.assertEqual(pa, pb)
            self.assertEqual(pa, sorted(pa))
            self.assertEqual(walk(a), walk(b), call[0])
            self.assertEqual(sorted(walk(a)), pa)
        # aggregate reads what the others wrote.
        out = self.out("agg")
        self.go(self.CALLS[5], out)
        self.go(self.CALLS[6], out)
        raw = os.path.join(out, ".raw", "versions")
        self.go(["aggregate", raw], self.out("agg1"))
        self.go(["aggregate", raw], self.out("agg2"))
        self.assertEqual(walk(self.out("agg1")), walk(self.out("agg2")))

    def test_a_second_run_over_the_same_root_changes_nothing(self):
        out = self.out()
        self.go(self.CALLS[0], out)
        first = walk(out)
        self.go(self.CALLS[0], out)
        self.assertEqual(walk(out), first)

    def test_json_format(self):
        checked = 0
        for call in self.CALLS:
            out = self.out("f-" + call[0])
            paths, _ = self.go(call, out)
            for rel in paths:
                with open(os.path.join(out, *rel.split("/")), "rb") as fh:
                    raw = fh.read()
                self.assertNotIn(b"\r", raw, rel)
                if rel.endswith(".json"):
                    text = raw.decode("utf-8")
                    self.assertTrue(text.endswith("\n") and not text.endswith("\n\n"), rel)
                    self.assertEqual(text, json.dumps(json.loads(text), indent=2, sort_keys=True,
                                                      ensure_ascii=False) + "\n", rel)
                    checked += 1
                elif raw:
                    self.assertTrue(raw.endswith(b"\n"), rel)
        self.assertGreater(checked, 15)

    def test_non_ascii_is_kept_not_escaped(self):
        folder = os.path.join(self.tmp, "n")
        shutil.copytree(NEXUS, folder)
        with open(os.path.join(folder, "anonymous.json"), "w", encoding="utf-8") as fh:
            json.dump({"realmName": "Réålm"}, fh, ensure_ascii=False)
        _p, out = self.go(["nexus", folder, "--store", "s1"])
        raw = self.read(out, "nexus/s1/anonymous.json")
        self.assertIn("Réålm", raw)


if __name__ == "__main__":
    unittest.main()
