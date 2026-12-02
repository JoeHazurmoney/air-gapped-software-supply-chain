"""Keep every lab host's identity the same across the files that name it.

A host appears in the PXE list (MAC, IP), the Ansible inventory (IP, groups,
data disk), the VM presets (MAC, sizes, uplink) and the power-script list (IP).
These tests catch a typo in one of them before an install does.

Needs PyYAML, so run it in a job image (see lab/README.md), not on Windows.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
PXE_YML = ROOT / "lab" / "inventory" / "group_vars" / "pxe_servers.yml"
HOSTS_YML = ROOT / "lab" / "inventory" / "hosts.yml"
PRESETS_PS1 = ROOT / "lab" / "hyperv" / "New-SupplyChainVm.ps1"
COMMON_PS1 = ROOT / "lab" / "hyperv" / "LabCommon.ps1"
PACKAGE_LIST = ROOT / "lab" / "files" / "pilot01-packages.txt"
PLAYBOOKS = ROOT / "lab" / "playbooks"
KS_TEMPLATE = ROOT / "lab" / "playbooks" / "templates" / "tgta-pilot01.ks.j2"

PXE_VM = "bootc-lab-pxe"
# The data disk sits in SCSI slot 1 (New-SupplyChainVm.ps1). sdX names can swap between
# boots on Hyper-V, so the inventory names it by this stable link.
DATA_DISK_PATH = "/dev/disk/by-path/acpi-MSFT1000:00-scsi-0:0:0:1"
MAC_RE = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")

# One $Presets row, for example:
#   'vet-store01' = @{ Mac = '020077000083'; UplinkMac = ''; MemoryGB = 6; DiskGB = 60;  DataDiskGB = 200; NoUplink = $true }
PRESET_RE = re.compile(
    r"^\s*'(?P<name>[\w-]+)'\s*=\s*@\{\s*"
    r"Mac\s*=\s*'(?P<Mac>[0-9A-Fa-f]{12})'\s*;\s*"
    r"UplinkMac\s*=\s*'(?P<UplinkMac>[0-9A-Fa-f]{12})?'\s*;\s*"
    r"MemoryGB\s*=\s*(?P<MemoryGB>\d+)\s*;\s*"
    r"DiskGB\s*=\s*(?P<DiskGB>\d+)\s*;\s*"
    r"DataDiskGB\s*=\s*(?P<DataDiskGB>\d+)\s*;\s*"
    r"NoUplink\s*=\s*\$(?P<NoUplink>true|false)\s*\}\s*$",
    re.MULTILINE,
)

# One $LabVms row, for example:
#   [pscustomobject]@{ Name = 'vet-store01';   Ip = '10.77.0.131'; StopTimeoutSec = 600 }
LAB_VM_RE = re.compile(
    r"^\s*\[pscustomobject\]@\{\s*"
    r"Name\s*=\s*'(?P<Name>[\w-]+)'\s*;\s*"
    r"Ip\s*=\s*'(?P<Ip>\d+\.\d+\.\d+\.\d+)'\s*;\s*"
    r"StopTimeoutSec\s*=\s*(?P<StopTimeoutSec>\d+)\s*\}\s*$",
    re.MULTILINE,
)


def norm_mac(s: str) -> str:
    """Lowercase hex with colons, from '02007700008C' or '02:00:77:00:00:8C'."""
    digits = re.sub(r"[^0-9a-fA-F]", "", s).lower()
    if len(digits) != 12:
        raise ValueError(f"not a MAC address: {s!r}")
    return ":".join(digits[i:i + 2] for i in range(0, 12, 2))


def load_pxe_hosts() -> dict[str, dict]:
    data = yaml.safe_load(PXE_YML.read_text(encoding="utf-8"))
    return {h["name"]: {"mac": h["mac"], "ip": h["ip"]} for h in data["bootc_pxe_hosts"]}


def load_inventory() -> dict[str, dict]:
    """Every host with an ansible_host, with the groups it sits in (all levels)."""
    data = yaml.safe_load(HOSTS_YML.read_text(encoding="utf-8"))
    rows: list[tuple[str, dict, tuple[str, ...]]] = []

    def walk(group_name: str, group: dict | None, ancestors: tuple[str, ...]) -> None:
        group = group or {}
        chain = ancestors + (group_name,)
        for host, vars_ in (group.get("hosts") or {}).items():
            rows.append((host, vars_ or {}, chain))
        for child_name, child in (group.get("children") or {}).items():
            walk(child_name, child, chain)

    for name, group in data["all"]["children"].items():
        walk(name, group, ())

    # A host is listed again, without vars, to join another group. Take the
    # address and data disk from the row that has them, the groups from all rows.
    found: dict[str, dict] = {}
    for host, vars_, _ in rows:
        if host != PXE_VM and "ansible_host" in vars_:
            found[host] = {"ip": vars_["ansible_host"], "groups": set(), "data_disk": vars_.get("data_disk")}
    for host, _, chain in rows:
        if host in found:
            found[host]["groups"].update(chain)
    return found


def parse_presets() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for m in PRESET_RE.finditer(PRESETS_PS1.read_text(encoding="utf-8")):
        out[m["name"]] = {
            "Mac": m["Mac"],
            "UplinkMac": m["UplinkMac"] or "",
            "MemoryGB": int(m["MemoryGB"]),
            "DiskGB": int(m["DiskGB"]),
            "DataDiskGB": int(m["DataDiskGB"]),
            "NoUplink": m["NoUplink"] == "true",
        }
    return out


def parse_lab_vms() -> list[dict]:
    return [
        {"Name": m["Name"], "Ip": m["Ip"], "StopTimeoutSec": int(m["StopTimeoutSec"])}
        for m in LAB_VM_RE.finditer(COMMON_PS1.read_text(encoding="utf-8"))
    ]


class LabHostsTest(unittest.TestCase):
    def test_parsers_find_every_host(self):
        self.assertGreaterEqual(len(parse_presets()), len(load_pxe_hosts()))
        self.assertGreaterEqual(len(parse_lab_vms()), 8)
        self.assertEqual(parse_presets()["acquire01"]["MemoryGB"], 2)

    def test_pxe_macs_are_lowercase_with_colons(self):
        for name, h in load_pxe_hosts().items():
            self.assertRegex(h["mac"], MAC_RE, name)

    def test_every_pxe_host_has_a_matching_preset(self):
        presets = parse_presets()
        # Two-way: a preset with no PXE entry would make a VM that never installs.
        self.assertEqual(set(presets), set(load_pxe_hosts()))
        for name, h in load_pxe_hosts().items():
            self.assertIn(name, presets)
            self.assertEqual(norm_mac(presets[name]["Mac"]), h["mac"], name)

    def test_lab_mac_ends_in_the_ip_octet(self):
        for name, h in load_pxe_hosts().items():
            self.assertEqual(int(h["mac"].split(":")[-1], 16), int(h["ip"].split(".")[-1]), name)

    def test_uplink_mac_rule(self):
        for name, p in parse_presets().items():
            if p["NoUplink"]:
                self.assertEqual(p["UplinkMac"], "", name)
            else:
                lab = norm_mac(p["Mac"]).split(":")
                lab[3] = "01"
                self.assertEqual(norm_mac(p["UplinkMac"]), ":".join(lab), name)

    def test_pxe_list_and_inventory_name_the_same_hosts(self):
        pxe, inv = load_pxe_hosts(), load_inventory()
        self.assertEqual(set(pxe), set(inv))
        for name, h in pxe.items():
            self.assertEqual(h["ip"], inv[name]["ip"], name)

    def test_data_disk_matches_preset(self):
        presets = parse_presets()
        for name, h in load_inventory().items():
            if h["data_disk"]:
                self.assertEqual(h["data_disk"]["size_gb"], presets[name]["DataDiskGB"], name)
                self.assertEqual(h["data_disk"]["device"], DATA_DISK_PATH, name)
            else:
                self.assertEqual(presets[name]["DataDiskGB"], 0, name)

    def test_isolated_hosts_have_no_uplink(self):
        presets = parse_presets()
        for name, h in load_inventory().items():
            if "isolated" in h["groups"]:
                self.assertTrue(presets[name]["NoUplink"], name)
            if "acquire" in h["groups"]:
                self.assertFalse(presets[name]["NoUplink"], name)

    def test_target_a_hosts_are_in_their_range(self):
        members = {n: h for n, h in load_inventory().items() if "target_a" in h["groups"]}
        self.assertEqual(set(members), {"tgta-import01", "tgta-pilot01", "tgta-pilot02"})
        for name, h in members.items():
            self.assertIn(int(h["ip"].split(".")[-1]), range(140, 150), name)

    def test_target_a_presets_match_p17(self):
        presets = parse_presets()
        expected = {
            "tgta-import01": {"MemoryGB": 5, "DiskGB": 60, "DataDiskGB": 100},
            "tgta-pilot01": {"MemoryGB": 2, "DiskGB": 40, "DataDiskGB": 0},
            "tgta-pilot02": {"MemoryGB": 2, "DiskGB": 40, "DataDiskGB": 0},
        }
        for name, want in expected.items():
            self.assertIn(name, presets)
            for key, value in want.items():
                self.assertEqual(presets[name][key], value, f"{name} {key}")

    def test_target_a_data_disk(self):
        inv = load_inventory()
        self.assertIn("tgta-import01", inv)
        self.assertEqual(
            inv["tgta-import01"]["data_disk"],
            {"device": DATA_DISK_PATH, "size_gb": 100, "label": "blobstore", "mount": "/var/lib/blobstore"},
        )

    def test_lab_vms_ips_match_inventory(self):
        inv = load_inventory()
        for vm in parse_lab_vms():
            if vm["Name"] == PXE_VM:
                self.assertEqual(vm["Ip"], "10.77.0.10")
            else:
                self.assertIn(vm["Name"], inv)
                self.assertEqual(vm["Ip"], inv[vm["Name"]]["ip"], vm["Name"])

    def test_every_supply_chain_host_is_in_lab_vms(self):
        names = [vm["Name"] for vm in parse_lab_vms()]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(names) - {PXE_VM}, set(load_inventory()))

    def test_lab_vms_order(self):
        vms = parse_lab_vms()
        self.assertEqual(vms[0]["Name"], PXE_VM)
        self.assertEqual([vm["Name"] for vm in vms[-3:]], ["tgta-import01", "tgta-pilot01", "tgta-pilot02"])
        timeouts = {vm["Name"]: vm["StopTimeoutSec"] for vm in vms}
        self.assertEqual(timeouts["tgta-import01"], 600)
        self.assertEqual(timeouts["tgta-pilot01"], 300)
        self.assertEqual(timeouts["tgta-pilot02"], 300)

    def test_package_mode_hosts_use_their_own_kickstart(self):
        # A host with its own ks_url gets no Kickstart from bootc_pxe, so only
        # package hosts may set one. An image host with one would skip its image.
        pxe = yaml.safe_load(PXE_YML.read_text(encoding="utf-8"))["bootc_pxe_hosts"]
        ks_urls = {h["name"]: h.get("ks_url") for h in pxe}
        members = [n for n, h in load_inventory().items() if "package_mode" in h["groups"]]
        self.assertIn("tgta-pilot01", members)
        for name in members:
            self.assertRegex(ks_urls[name] or "", rf"/bootc/supply-chain/{re.escape(name)}\.ks$", name)
        for name, url in ks_urls.items():
            if name not in members:
                self.assertIsNone(url, name)

    def test_package_mode_vars(self):
        group_vars = ROOT / "lab" / "inventory" / "group_vars"
        pkg = yaml.safe_load((group_vars / "package_mode.yml").read_text(encoding="utf-8"))
        self.assertEqual(pkg["lab_host_mode"], "package")
        self.assertEqual(len(pkg["pilot_advisory_old"]), 3)
        for nevra in pkg["pilot_advisory_old"]:
            self.assertIn("1.26.3-16.el10_3.1.alma.3", nevra)
        # Only target A's repos may be on; test_pilot_repos.py ties the ids to the catalog (#168).
        self.assertEqual(len(pkg["pilot_allowed_repos"]), 4)
        for repo_id in pkg["pilot_allowed_repos"]:
            self.assertTrue(repo_id.startswith("target-a-"), repo_id)
        everyone = yaml.safe_load((group_vars / "all.yml").read_text(encoding="utf-8"))
        self.assertEqual(everyone["lab_host_mode"], "image")

    def test_package_list_pins_old_nginx(self):
        lines = [l.strip() for l in PACKAGE_LIST.read_text(encoding="utf-8").splitlines()]
        entries = [l for l in lines if l and not l.startswith("#")]
        self.assertIn("nginx-1.26.3-16.el10_3.1.alma.3", entries)
        self.assertIn("@core", entries)
        self.assertIn("firewalld", entries)
        self.assertIn("gnupg2", entries)
        # One nginx line, and it names the old build: a bare "nginx" would pull the newest.
        self.assertEqual([e for e in entries if "nginx" in e], ["nginx-1.26.3-16.el10_3.1.alma.3"])

    def test_kickstart_template_is_package_mode(self):
        ks = KS_TEMPLATE.read_text(encoding="utf-8")
        self.assertNotIn("ostreecontainer", ks)
        self.assertNotIn("bootc ", ks.replace("bootc_pxe", ""))
        for needle in (
            "url --url=http://{{ lab_pxe_ip }}/bootc/supply-chain/pilot01-install/",
            "%packages --exclude-weakdeps",
            "firewall --enabled --service=ssh",
            "com_redhat_kdump --disable",
            "ignoredisk --only-use=",
            "enabled=0",
            "dnf-makecache.timer",
        ):
            self.assertIn(needle, ks)
        # The install disk comes from the PXE entry, so the Kickstart and the GRUB entry
        # can't name different disks. That entry must be the slot-0 anchor (issue #91).
        self.assertIn("bootc_pxe_hosts", ks)
        pxe = yaml.safe_load(PXE_YML.read_text(encoding="utf-8"))["bootc_pxe_hosts"]
        disk = next(h["disk"] for h in pxe if h["name"] == "tgta-pilot01")
        self.assertEqual(disk, "disk/by-path/acpi-MSFT1000:00-scsi-0:0:0:0")
        # Only one repo: the fixed install repo.
        self.assertEqual(len(re.findall(r"^url ", ks, re.MULTILINE)), 1)
        self.assertIsNone(re.search(r"^repo ", ks, re.MULTILINE))

    def test_kickstart_reads_the_package_list(self):
        ks = KS_TEMPLATE.read_text(encoding="utf-8")
        self.assertRegex(ks, r"lookup\(\s*'file'.*pilot01-packages\.txt")
        # The list lives in one file, so the repo build and the Kickstart can't drift.
        self.assertNotRegex(ks.split("%packages", 1)[1], r"(?m)^firewalld$")
        self.assertIn("pilot01-packages.txt", (ROOT / "lab" / "tools" / "pilot-install-repo.sh").read_text(encoding="utf-8"))

    def test_host_checks_branch_on_mode(self):
        # Package hosts have no bootc and no podman, so every task that touches either
        # must be skipped for them.
        tasks = yaml.safe_load((PLAYBOOKS / "tasks" / "host_checks.yml").read_text(encoding="utf-8"))
        touching = [t for t in tasks if re.search(r"bootc|podman", yaml.safe_dump(t))]
        self.assertGreaterEqual(len(touching), 4)
        for t in touching:
            self.assertIn("lab_host_mode", str(t.get("when", "")), t["name"])
        # The hostname check is for every mode.
        self.assertTrue(any("Hostname" in t["name"] and "when" not in t for t in tasks))

    def test_package_checks_cover_the_spec(self):
        text = (PLAYBOOKS / "tasks" / "package_host_checks.yml").read_text(encoding="utf-8")
        tasks = yaml.safe_load(text)
        asserts = [t for t in tasks if "ansible.builtin.assert" in t]
        self.assertEqual(len(asserts), 8)
        # The summary line's count is typed by hand: it must equal the number of asserts.
        said = re.search(r"package checks: (\d+) of (\d+) passed", text)
        self.assertIsNotNone(said)
        self.assertEqual((int(said.group(1)), int(said.group(2))), (len(asserts), len(asserts)))
        for needle in ("/run/ostree-booted", "almalinux-release", "repolist", "dnf-makecache.timer",
                       "pilot_advisory_old", "pilot_allowed_repos", "firewalld", "gnupg2",
                       "package checks: 8 of 8 passed"):
            self.assertIn(needle, text)
        # isolated.yml runs them for package hosts only.
        isolated = (PLAYBOOKS / "isolated.yml").read_text(encoding="utf-8")
        self.assertIn("tasks/package_host_checks.yml", isolated)
        self.assertRegex(isolated, r"package_host_checks\.yml\s+when: lab_host_mode == 'package'")

    def test_lab_health_skips_bootc_for_package_hosts(self):
        plays = yaml.safe_load((PLAYBOOKS / "lab_health.yml").read_text(encoding="utf-8"))
        first = plays[0]["tasks"][0]["block"]
        bootc = [t for t in first if "bootc" in yaml.safe_dump(t) and "command" in yaml.safe_dump(t)]
        self.assertEqual(len(bootc), 2, [t["name"] for t in bootc])
        for t in bootc:
            self.assertIn("lab_host_mode", str(t.get("when", "")), t["name"])
        self.assertIn("package mode", yaml.safe_dump(first))


    def test_pilot_scripts_use_the_pinned_job_image(self):
        pinned = "10.77.0.10:5000/bootstrap/acquire-tools:inputs-6a3a00ab0cde"
        for name in ("pilot-install-repo.sh", "pilot-closure.sh"):
            text = (ROOT / "lab" / "tools" / name).read_text(encoding="utf-8")
            self.assertIn(pinned, text, name)
            self.assertIn("falling back to", text, name)

    def test_closure_script_measures_against_the_pilots_own_database(self):
        text = (ROOT / "lab" / "tools" / "pilot-closure.sh").read_text(encoding="utf-8")
        for needle in ("SIZING_BASELINE_ROOTS", "SIZING_BASELINE_IMAGES", "--rpm-only",
                       "check_closure.py", "host/${host}:installed@sha256:", "rpm-qa.txt", "closure.txt"):
            self.assertIn(needle, text)
        # The real catalog must stay untouched: the script edits a scratch copy only.
        self.assertIn('cp -a "${repo_root}/catalog" "${out}/catalog"', text)
        self.assertEqual(text.count("exit 0"), 1)


if __name__ == "__main__":
    unittest.main()
