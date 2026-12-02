"""Keep the enclave firewall's data, templates, playbooks and policy document in step.

P1-F0-S4 draws the walls between the DMZ, the vetting enclave and target A with
firewalld on every host. The rules come from data in lab/inventory/group_vars/all.yml.
These tests catch a wrong CIDR, a missing exception or a drifting document
before a live run does. They read the templates and playbooks as text, because
the job image may lack Jinja2; the live --check --diff run shows the rendered files.

Needs PyYAML, so run it in a job image (see lab/README.md), not on Windows.
"""
from __future__ import annotations

import ipaddress
import re
import unittest
from pathlib import Path

import yaml

from test_lab_hosts import load_inventory

ROOT = Path(__file__).resolve().parents[2]
ALL_YML = ROOT / "lab" / "inventory" / "group_vars" / "all.yml"
NEXUS_YML = ROOT / "lab" / "inventory" / "group_vars" / "nexus_servers.yml"

# The first and last last-octet of each enclave's range (spec section 1)
RANGES = {"dmz": (120, 129), "vetting": (130, 139), "target_a": (140, 149)}
MGMT = "10.77.0.10"


def load_all_vars() -> dict:
    return yaml.safe_load(ALL_YML.read_text(encoding="utf-8"))


def host_enclave(name: str) -> str:
    """The one enclave a host belongs to, by its inventory groups."""
    enclaves = load_all_vars()["lab_enclaves"]
    groups = load_inventory()[name]["groups"]
    hits = [e for e, spec in enclaves.items() if groups & set(spec["groups"])]
    if len(hits) != 1:
        raise AssertionError(f"{name} is in {len(hits)} enclaves: {hits}")
    return hits[0]


def networks(cidrs: list[str]) -> list[ipaddress.IPv4Network]:
    return [ipaddress.ip_network(c) for c in cidrs]


class EnclaveDataTest(unittest.TestCase):
    def test_enclave_cidrs_cover_exact_ranges(self):
        enclaves = load_all_vars()["lab_enclaves"]
        self.assertEqual(set(enclaves), set(RANGES))
        for name, (first, last) in RANGES.items():
            want = list(ipaddress.summarize_address_range(
                ipaddress.ip_address(f"10.77.0.{first}"), ipaddress.ip_address(f"10.77.0.{last}")))
            got = list(ipaddress.collapse_addresses(networks(enclaves[name]["cidrs"])))
            self.assertEqual(got, want, name)

    def test_enclaves_do_not_overlap_and_exclude_mgmt(self):
        enclaves = load_all_vars()["lab_enclaves"]
        every = [(e, n) for e, spec in enclaves.items() for n in networks(spec["cidrs"])]
        for i, (e1, n1) in enumerate(every):
            for e2, n2 in every[i + 1:]:
                self.assertFalse(n1.overlaps(n2), f"{e1} {n1} overlaps {e2} {n2}")
            self.assertNotIn(ipaddress.ip_address(MGMT), n1, e1)

    def test_every_supply_chain_host_is_in_one_enclave(self):
        enclaves = load_all_vars()["lab_enclaves"]
        members = {n: h for n, h in load_inventory().items() if "supply_chain" in h["groups"]}
        self.assertEqual(len(members), 7)  # tgta-pilot01 (P1-F0-S3) is the seventh
        for name, h in members.items():
            enclave = host_enclave(name)  # fails when a host is in none, or in two
            ip = ipaddress.ip_address(h["ip"])
            self.assertTrue(any(ip in n for n in networks(enclaves[enclave]["cidrs"])), f"{name} {ip} not in {enclave}")

    def test_exceptions_are_exactly_two(self):
        data = load_all_vars()
        rows = [{k: r[k] for k in ("to", "from", "port")} for r in data["lab_fw_exceptions"]]
        self.assertEqual(rows, [
            {"to": "vet-store01", "from": "acquire01", "port": 8443},
            {"to": "dmz-git01", "from": "acquire01", "port": 443},
        ])
        for r in data["lab_fw_exceptions"]:
            self.assertTrue(r["why"], r)
        nexus = yaml.safe_load(NEXUS_YML.read_text(encoding="utf-8"))
        self.assertEqual(data["lab_fw_exceptions"][0]["port"], nexus["intake_port"])

    def test_exception_hosts_exist_in_different_enclaves_or_mgmt_only(self):
        inv = load_inventory()
        for r in load_all_vars()["lab_fw_exceptions"]:
            self.assertIn(r["to"], inv)
            self.assertIn(r["from"], inv)
        # The vetting flow must really cross a zone; the DMZ flow reaches a mgmt-only host.
        first = load_all_vars()["lab_fw_exceptions"][0]
        self.assertNotEqual(host_enclave(first["from"]), host_enclave(first["to"]))

    def test_mgmt_only_hosts_exist(self):
        data = load_all_vars()
        inv = load_inventory()
        self.assertEqual(data["lab_fw_mgmt_only"], ["dmz-git01"])
        for name in data["lab_fw_mgmt_only"]:
            self.assertIn(name, inv)

    def test_mgmt_source_and_switches(self):
        data = load_all_vars()
        self.assertEqual(data["lab_mgmt_sources"], [f"{MGMT}/32"])
        self.assertIs(data["lab_enclave_firewall"], True)
        # Off by default; P1-F8-S3 sets it for tgta-pilot02 (Joe, 2026-11-27)
        self.assertIs(data["enclave_firewall_exempt"], False)

    def test_probe_ports_cover_every_exception_port(self):
        data = load_all_vars()
        ports = data["enclave_probe_ports"]
        self.assertEqual(len(ports), len(set(ports)))
        for r in data["lab_fw_exceptions"]:
            self.assertIn(r["port"], ports)
        # Two ports no lab service uses: they prove default deny, not just a closed service
        self.assertIn(9090, ports)
        self.assertIn(60999, ports)


# ---- Task 4: templates and the zone playbook (read as text and YAML, not rendered)

PLAY_DIR = ROOT / "lab" / "playbooks"
TPL_DIR = PLAY_DIR / "templates" / "firewalld"
FIREWALL_YML = PLAY_DIR / "enclave_firewall.yml"


def tpl(name: str) -> str:
    return (TPL_DIR / f"{name}.xml.j2").read_text(encoding="utf-8")


def flat_tasks(tasks: list) -> list[dict]:
    """Every task in document order, with the tasks inside blocks."""
    out: list[dict] = []
    for t in tasks:
        if "block" in t:
            out.append({k: v for k, v in t.items() if k != "block"})
            out.extend(flat_tasks(t["block"]))
        else:
            out.append(t)
    return out


def load_firewall_play() -> dict:
    return yaml.safe_load(FIREWALL_YML.read_text(encoding="utf-8"))[0]


class ZoneTemplateTest(unittest.TestCase):
    def test_sc_lab_rejects_by_default(self):
        text = tpl("sc-lab")
        self.assertIn('target="%%REJECT%%"', text)
        self.assertNotIn("<service", text)
        self.assertIn("{% for __e in __exceptions %}", text)
        self.assertEqual(text.count("{% for "), 1)
        self.assertIn("<accept/>", text)

    def test_forward_policies_mirror_zones(self):
        # A zone says %%REJECT%%; a policy says REJECT. Same answer.
        def policy_target(zone_target: str) -> str:
            return zone_target.replace("%%", "")

        for zone in ("sc-lab", "sc-peers", "sc-containers"):
            zone_text, pol = tpl(zone), tpl(f"{zone}-fwd")
            zone_target = re.search(r'<zone target="([^"]+)"', zone_text)[1]
            self.assertIn(f'<policy target="{policy_target(zone_target)}"', pol, zone)
            self.assertIn(f'<ingress-zone name="{zone}"/>', pol, zone)
            self.assertIn('<egress-zone name="ANY"/>', pol, zone)
        self.assertIn("{% for __e in __exceptions %}", tpl("sc-lab-fwd"))

    def test_peers_and_containers_take_their_sources_from_facts(self):
        self.assertIn('<zone target="ACCEPT">', tpl("sc-peers"))
        self.assertIn("{% for __cidr in __peer_sources %}", tpl("sc-peers"))
        self.assertIn('<zone target="ACCEPT">', tpl("sc-containers"))
        self.assertIn("{% for __cidr in __container_subnets %}", tpl("sc-containers"))


class ZonePlaybookTest(unittest.TestCase):
    def test_peers_written_before_lab_nic_moves(self):
        play = load_firewall_play()
        self.assertEqual(play["serial"], 1)
        self.assertTrue(play["any_errors_fatal"])
        tasks = flat_tasks(play["tasks"])

        def index(pred) -> int:
            return next(i for i, t in enumerate(tasks) if pred(t))

        peers = index(lambda t: "template" in str(t) and "sc-peers.xml.j2" in str(t))
        lab = index(lambda t: "template" in str(t) and "sc-lab.xml.j2" in str(t))
        flush = index(lambda t: t.get("ansible.builtin.meta") == "flush_handlers")
        move = index(lambda t: "nmcli" in str(t) and "connection.zone" in str(t) and "sc-lab" in str(t))
        self.assertLess(peers, flush)
        self.assertLess(lab, flush)
        self.assertLess(flush, move)  # the zones are loaded before the NIC moves

    def test_policies_written_between_peers_and_lab(self):
        text = FIREWALL_YML.read_text(encoding="utf-8")
        order = [text.index(f"firewalld/{n}.xml.j2") for n in ("sc-peers", "sc-containers")]
        pol = text.index('src: "firewalld/{{ item }}.xml.j2"')
        order += [pol, text.index("firewalld/sc-lab.xml.j2")]
        self.assertEqual(order, sorted(order))

    def test_log_denied_is_set(self):
        self.assertIn("LogDenied=unicast", FIREWALL_YML.read_text(encoding="utf-8"))

    def test_off_form_moves_the_nic_before_deleting_files(self):
        play = load_firewall_play()
        off = next(t for t in play["tasks"] if t.get("name") == "Zones and policies are removed")
        self.assertEqual(off["when"], "not (lab_enclave_firewall | bool)")
        tasks = flat_tasks(off["block"])
        move = next(i for i, t in enumerate(tasks) if "nmcli" in str(t) and "connection.zone" in str(t))
        delete = next(i for i, t in enumerate(tasks) if "state" in str(t) and "absent" in str(t))
        self.assertLess(move, delete)
        # Only sc-* files, never firewalld's own
        text = FIREWALL_YML.read_text(encoding="utf-8")
        files = re.findall(r'- "\{\{ __(?:zone|policy)_dir \}\}/([\w-]+)\.xml"', text)
        self.assertEqual(sorted(files), sorted(["sc-lab", "sc-peers", "sc-containers", "sc-lab-fwd", "sc-peers-fwd", "sc-containers-fwd"]))

    def test_exempt_host_is_skipped_and_named(self):
        tasks = load_firewall_play()["tasks"]
        say, stop = tasks[0], tasks[1]  # first of all, before anything touches the host
        self.assertEqual(say["ansible.builtin.debug"]["msg"], "EXEMPT {{ inventory_hostname }}")
        self.assertEqual(say["when"], "enclave_firewall_exempt | bool")
        self.assertEqual(stop["ansible.builtin.meta"], "end_host")
        self.assertEqual(stop["when"], "enclave_firewall_exempt | bool")

    def test_port_opens_skip_when_zones_on(self):
        for name, task_name in (("gitlab.yml", "Open HTTP, HTTPS and Git SSH"), ("nexus.yml", "Open caddy-nexus and, where there is one, the intake port")):
            plays = yaml.safe_load((PLAY_DIR / name).read_text(encoding="utf-8"))
            tasks = [t for p in plays for t in flat_tasks(p.get("tasks", []))]
            task = next(t for t in tasks if t.get("name") == task_name)
            self.assertIn("lab_enclave_firewall", task["when"], name)
            self.assertIn("not", task["when"], name)

    # ---- Review fixes (B to F)

    def test_firewalld_is_enabled_and_started_before_the_assert_and_the_templates(self):
        tasks = flat_tasks(load_firewall_play()["tasks"])

        def index(pred) -> int:
            return next(i for i, t in enumerate(tasks) if pred(t))

        enable = index(lambda t: "ansible.builtin.systemd_service" in t)
        task = tasks[enable]["ansible.builtin.systemd_service"]
        self.assertEqual((task["name"], task["enabled"], task["state"]), ("firewalld", True, "started"))
        assert_ = index(lambda t: t.get("name") == "firewalld runs here")
        first_template = index(lambda t: "ansible.builtin.template" in t)
        self.assertLess(enable, assert_)
        self.assertLess(enable, first_template)
        # It is not in the on-only block: the off form leaves firewalld running, so it needs it too
        top = [t.get("ansible.builtin.systemd_service") for t in load_firewall_play()["tasks"]]
        self.assertTrue(any(top))

    def test_firewalld_directories_keep_their_mode_and_the_config_is_checked_before_the_reload(self):
        tasks = flat_tasks(load_firewall_play()["tasks"])
        dirs = next(t for t in tasks if t.get("name") == "Firewalld directories exist")
        self.assertNotIn("mode", dirs["ansible.builtin.file"])
        last_template = max(i for i, t in enumerate(tasks) if "ansible.builtin.template" in t and "firewalld/" in str(t))
        check = next(i for i, t in enumerate(tasks) if "--check-config" in str(t))
        flush = next(i for i, t in enumerate(tasks) if t.get("ansible.builtin.meta") == "flush_handlers")
        self.assertLess(last_template, check)
        self.assertLess(check, flush)  # bad XML fails before anything is loaded or the NIC moves
        self.assertIs(tasks[check]["check_mode"], False)

    def test_nic_moves_with_firewalld_then_networkmanager_and_no_connection_up(self):
        play = load_firewall_play()
        on = next(t for t in play["tasks"] if t.get("name") == "Zones and policies are written")
        tasks = flat_tasks(on["block"])

        def index(pred) -> int:
            return next(i for i, t in enumerate(tasks) if pred(t))

        flush = index(lambda t: t.get("ansible.builtin.meta") == "flush_handlers")
        fw = index(lambda t: "--change-interface" in str(t) and "--permanent" in str(t) and "sc-lab" in str(t))
        modify = index(lambda t: "nmcli" in str(t) and "connection.zone" in str(t) and "sc-lab" in str(t))
        reapply = index(lambda t: "nmcli" in str(t) and "reapply" in str(t))
        wait_reload = index(lambda t: "ansible.builtin.wait_for_connection" in t)
        wait_after = max(i for i, t in enumerate(tasks) if "ansible.builtin.wait_for_connection" in t)
        self.assertLess(flush, wait_reload)  # the session survived the reload
        self.assertLess(wait_reload, fw)
        self.assertLess(fw, modify)
        self.assertLess(modify, reapply)
        self.assertLess(reapply, wait_after)
        for t in tasks:  # `connection up` would drop the session
            self.assertNotIn("up", (t.get("ansible.builtin.command") or {}).get("argv", []), t)

    def test_second_run_does_not_move_the_nic_again(self):
        # Live finding (vet-store01, 2026-11-28): on a host where NetworkManager holds the NIC,
        # `--permanent --change-interface` stores the zone in the NM profile and leaves the
        # <interface> out of sc-lab.xml. `--query-interface` then says "no" on every run, so the
        # move and the reapply ran again (changed=2). `--list-interfaces` does show the NIC.
        play = load_firewall_play()
        on = next(t for t in play["tasks"] if t.get("name") == "Zones and policies are written")
        tasks = flat_tasks(on["block"])
        listing = next(t for t in tasks if "--list-interfaces" in str(t) and "--permanent" in str(t))
        self.assertIs(listing["check_mode"], False)
        self.assertIs(listing["failed_when"], False)  # the zone doesn't exist yet on the first run
        move = next(t for t in tasks if "--change-interface" in str(t))
        self.assertIn("__nic_in_lab", move["when"])
        self.assertIn("__nic_in_perm", move["when"])
        self.assertEqual(move["register"], "__moved")
        reapply = next(t for t in tasks if "nmcli" in str(t) and "reapply" in str(t))
        self.assertIn("__moved is changed", reapply["when"])
        self.assertNotIn("__nic_in_lab", reapply["when"])

    def test_sc_lab_template_lists_the_nic_only_once_it_is_permanent(self):
        text = tpl("sc-lab")
        # firewalld writes the interface after the rules; the template must match so a re-run changes nothing
        self.assertIn('<interface name="{{ __lab_nic }}"/>', text)
        self.assertLess(text.index("{% endfor %}"), text.index("<interface"))
        self.assertLess(text.index("<interface"), text.index("</zone>"))
        self.assertIn("{% if __nic_in_lab | bool %}", text)
        self.assertNotIn("<!--", text)  # firewalld rewrites the file and drops comments

    def test_route_is_removed_with_its_gateway(self):
        text = CHECKS_YML.read_text(encoding="utf-8")
        self.assertIn('argv: [ip, route, del, "{{ __nexus_subnet | default(\'10.89.0.0/24\') }}", via, "{{ __store_ip }}"]', text)

    def test_port_opens_skip_only_when_the_zones_own_the_host(self):
        # Zones on and not exempt: skip. Zones off, or the host is exempt: open. No firewalld: never.
        # (The job image has no Jinja2, so the expression is compared as text.)
        want = "__fw.rc == 0 and not (lab_enclave_firewall | bool and not (enclave_firewall_exempt | default(false) | bool))"
        for name, task_name in (("gitlab.yml", "Open HTTP, HTTPS and Git SSH"), ("nexus.yml", "Open caddy-nexus and, where there is one, the intake port")):
            plays = yaml.safe_load((PLAY_DIR / name).read_text(encoding="utf-8"))
            task = next(t for p in plays for t in flat_tasks(p.get("tasks", [])) if t.get("name") == task_name)
            self.assertEqual(task["when"], want, name)


# ---- Task 5: the checks

CHECKS_YML = PLAY_DIR / "enclave_checks.yml"
PROBE_YML = PLAY_DIR / "tasks" / "enclave_probe.yml"
REACH_YML = PLAY_DIR / "intake_reach_checks.yml"


def expected(src: str, dst: str, port: int) -> str:
    """What the data says: `open` where the firewall lets a packet through, else `closed`.

    Same enclave counts, except to a management-only host; so do the named flows.
    The provisioning VM (management) reaches every host.
    """
    data = load_all_vars()
    if src == "bootc-lab-pxe":
        return "open"
    named = any(r["from"] == src and r["to"] == dst and r["port"] == port for r in data["lab_fw_exceptions"])
    same = host_enclave(src) == host_enclave(dst) and dst not in data["lab_fw_mgmt_only"]
    return "open" if (same or named) else "closed"


class ChecksTest(unittest.TestCase):
    def test_expectations_from_data(self):
        # The DMZ uplink host reaches exactly the two named flows
        self.assertEqual(expected("acquire01", "vet-store01", 8443), "open")
        self.assertEqual(expected("acquire01", "dmz-git01", 443), "open")
        self.assertEqual(expected("acquire01", "vet-store01", 443), "closed")
        self.assertEqual(expected("acquire01", "dmz-git01", 22), "closed")  # a management-only host
        self.assertEqual(expected("acquire01", "vet-git01", 22), "closed")
        self.assertEqual(expected("acquire01", "tgta-import01", 22), "closed")
        # The vetting enclave never starts a connection to the DMZ, and no flow is named for it
        self.assertEqual(expected("vet-store01", "acquire01", 443), "closed")
        self.assertEqual(expected("vet-git01", "dmz-git01", 443), "closed")
        self.assertEqual(expected("vet-git01", "vet-store01", 5002), "open")
        # dmz-git01 reaches its own enclave's other host, and nothing past it
        self.assertEqual(expected("dmz-git01", "acquire01", 22), "open")
        self.assertEqual(expected("dmz-git01", "vet-store01", 8443), "closed")
        self.assertEqual(expected("tgta-import01", "tgta-pilot02", 443), "open")
        self.assertEqual(expected("tgta-import01", "vet-git01", 22), "closed")
        self.assertEqual(expected("bootc-lab-pxe", "dmz-git01", 22), "open")
        # The playbook builds __expect from the same three vars, and nothing else
        text = CHECKS_YML.read_text(encoding="utf-8")
        expect = text[text.index("__expect for this source"):text.index("__log_since")]
        for name in ("lab_enclaves", "lab_fw_mgmt_only", "lab_fw_exceptions"):
            self.assertIn(name, text, name)
        self.assertIn("__enclave_of", expect)
        self.assertIn("lab_fw_mgmt_only", expect)
        self.assertIn("lab_fw_exceptions", expect)
        self.assertIn("enclave_probe_ports", expect)
        self.assertNotRegex(expect, r"10\.77\.0\.\d+")  # no hand-listed address

    def test_checks_have_the_tags_the_plan_names(self):
        plays = yaml.safe_load(CHECKS_YML.read_text(encoding="utf-8"))
        tags = {t for p in plays for t in p.get("tags", [])}
        self.assertEqual(tags, {"always", "acquire01", "route", "dmz-git01", "vetting", "target_a", "mgmt", "log"})

    def test_route_probe_cleans_up(self):
        plays = yaml.safe_load(CHECKS_YML.read_text(encoding="utf-8"))
        route = next(p for p in plays if "route" in p.get("tags", []))
        blocks = [t for t in route["tasks"] if "block" in t]
        self.assertEqual(len(blocks), 1)
        always = blocks[0]["always"]
        self.assertTrue(any(
            t.get("ansible.builtin.command", {}).get("argv", [])[:3] == ["ip", "route", "del"] for t in always))
        # The route is added inside the block, so it is always removed
        self.assertTrue(any(
            t.get("ansible.builtin.command", {}).get("argv", [])[:3] == ["ip", "route", "add"] for t in blocks[0]["block"]))

    def test_exempt_hosts_are_named_and_left_out_of_the_checks(self):
        plays = yaml.safe_load(CHECKS_YML.read_text(encoding="utf-8"))
        first = plays[0]["tasks"]
        self.assertEqual(first[0]["ansible.builtin.debug"]["msg"], "EXEMPT {{ inventory_hostname }}")
        self.assertEqual(first[0]["when"], "enclave_firewall_exempt | bool")
        self.assertEqual(first[1]["ansible.builtin.group_by"]["key"], "enclave_checked")
        self.assertEqual(first[1]["when"], "not (enclave_firewall_exempt | bool)")
        # Every source play runs on checked hosts only
        for p in plays[1:]:
            self.assertTrue(p["hosts"] == "localhost" or p["hosts"].startswith("enclave_checked"), p["name"])

    def test_probe_asserts_and_check_mode_runs_it(self):
        tasks = yaml.safe_load(PROBE_YML.read_text(encoding="utf-8"))
        probe = next(t for t in tasks if "ansible.builtin.shell" in t)
        self.assertIs(probe["check_mode"], False)
        self.assertTrue(any("ansible.builtin.assert" in t for t in tasks))
        self.assertIn("</dev/tcp/", probe["ansible.builtin.shell"]["cmd"])

    def test_reach_table_is_asserted(self):
        text = REACH_YML.read_text(encoding="utf-8")
        self.assertNotIn("PRINTED, NOT ASSERTED", text)
        self.assertNotIn("printed, not asserted", text)
        plays = yaml.safe_load(text)
        tasks = [t for p in plays for t in flat_tasks(p["tasks"])]
        self.assertTrue(any(
            "ansible.builtin.assert" in t and "__expect_open" in str(t) and "Port table" in t.get("name", "")
            for t in tasks))
        # The named flows come from the data, not from a second list
        self.assertIn("lab_fw_exceptions", text[text.index("__expect_open:"):text.index("tasks:")])


# ---- Task 6: the policy document

POLICY_MD = ROOT / "docs" / "policy" / "dmz-to-vetting-firewall.md"
IP_RE = re.compile(r"\b\d+\.\d+\.\d+\.\d+\b")


def policy_rows() -> list[list[str]]:
    """The rule table's data rows: the cells of each `|` row under the header and divider."""
    rows = []
    for line in POLICY_MD.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("|") and line.endswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if cells[0].lower() == "source" or set("".join(cells)) <= set("-: "):
                continue
            rows.append(cells)
    return rows


class PolicyDocTest(unittest.TestCase):
    def test_policy_doc_matches_exceptions(self):
        inv = load_inventory()
        rows = policy_rows()
        allows = [r for r in rows if r[4].lower() == "allow"]
        want = [
            (inv[e["from"]]["ip"], inv[e["to"]]["ip"], str(e["port"]), "tcp")
            for e in load_all_vars()["lab_fw_exceptions"]
        ]
        got = []
        for r in allows:
            src, dst = IP_RE.search(r[0]), IP_RE.search(r[1])
            self.assertTrue(src and dst, r)
            got.append((src[0], dst[0], r[2], r[3].lower()))
        self.assertEqual(sorted(got), sorted(want))
        # Default deny comes last: any source, any destination, refuse and log
        last = rows[-1]
        self.assertEqual([c.lower() for c in last[:5]], ["any", "any", "any", "any", "deny and log"])
        self.assertEqual(len([r for r in rows if r[4].lower() == "deny and log"]), 1)
        # Every row says why
        for r in rows:
            self.assertTrue(r[5], r)


class MergedStoriesTest(unittest.TestCase):
    """What the merge with F0-S3 (the package pilot) and F7-S1 (target A's Nexus) must keep true."""

    def test_package_pilot_is_in_target_a_and_not_exempt(self):
        inv = load_inventory()
        self.assertEqual(host_enclave("tgta-pilot01"), "target_a")
        self.assertIn("package_mode", inv["tgta-pilot01"]["groups"])
        # The zone play reaches it through supply_chain, and nothing exempts it today
        self.assertIn("supply_chain", inv["tgta-pilot01"]["groups"])
        self.assertIs(load_all_vars()["enclave_firewall_exempt"], False)
        hostvars = ROOT / "lab" / "inventory" / "host_vars" / "tgta-pilot01.yml"
        self.assertFalse(hostvars.exists())

    def test_every_nexus_port_is_probed(self):
        # The probe table must cover what each store serves, so a wall in front of
        # caddy-nexus is seen from outside. tgta-import01 serves 443 and 5000.
        probed = set(load_all_vars()["enclave_probe_ports"])
        groups = ROOT / "lab" / "inventory" / "group_vars"
        for name in ("nexus_servers.yml", "target_stores.yml"):
            data = yaml.safe_load((groups / name).read_text(encoding="utf-8"))
            served = {443} | {v["caddy"] for v in data["nexus_docker_ports"].values()}
            self.assertLessEqual(served, probed, name)

    def test_target_store_checks_know_about_the_zones(self):
        text = (PLAY_DIR / "target_store_checks.yml").read_text(encoding="utf-8")
        self.assertIn("lab_enclave_firewall", text)
        self.assertIn("enclave_firewall_exempt", text)
        # Outside target A the firewall answers first, so the outsider gets no HTTP code
        self.assertIn("'000' if (lab_enclave_firewall | bool and not (enclave_firewall_exempt | default(false) | bool)) else '403'", text)
        self.assertIn("firewall-cmd, --permanent, --list-all-zones", text)
        self.assertNotIn("until P1-F0-S4", text)

    def test_nexus_intake_port_follows_the_store_switch(self):
        text = (PLAY_DIR / "nexus.yml").read_text(encoding="utf-8")
        self.assertIn("([intake_port] if nexus_intake_gateway | default(false) | bool else [])", text)


# ---- Published container ports (live finding 7, Task 8): firewalld accepts every DNAT'd
# packet before its forward policies, so a second table of ours decides them first.

NFT_TPL = PLAY_DIR / "templates" / "nft" / "sc-enclave.nft.j2"
UNIT_TPL = PLAY_DIR / "templates" / "nft" / "sc-enclave-nft.service.j2"
NFT_FILE = "/etc/nftables/sc-enclave.nft"
NFT_UNIT_FILE = "/etc/systemd/system/sc-enclave-nft.service"


def nft_context(host: str, nic: str = "eth0") -> dict:
    """The variables enclave_firewall.yml hands the template, worked out from the data."""
    data = load_all_vars()
    inv = load_inventory()
    own = [] if host in data["lab_fw_mgmt_only"] else data["lab_enclaves"][host_enclave(host)]["cidrs"]
    return {
        "ansible_managed": "Ansible managed",
        "__lab_nic": nic,
        "__own_cidrs": own,
        "__mgmt_sources": data["lab_mgmt_sources"],
        "__exceptions": [
            {"from": inv[r["from"]]["ip"], "port": r["port"], "why": r["why"]}
            for r in data["lab_fw_exceptions"] if r["to"] == host
        ],
    }


def render_nft(host: str, nic: str = "eth0") -> str:
    try:
        import jinja2
    except ImportError:
        raise unittest.SkipTest("jinja2 is not installed")
    env = jinja2.Environment(undefined=jinja2.StrictUndefined, keep_trailing_newline=True, trim_blocks=True)  # Ansible trims blocks too
    return env.from_string(NFT_TPL.read_text(encoding="utf-8")).render(**nft_context(host, nic))


def nft_rules(text: str) -> list[str]:
    """The rule lines of the one chain, in order (everything after the `type ...` line)."""
    lines = [ln.strip() for ln in text.splitlines()]
    start = next(i for i, ln in enumerate(lines) if ln.startswith("type filter hook"))
    return [ln for ln in lines[start + 1:] if ln and ln != "}" and not ln.startswith("#")]


class PublishedPortsTableTest(unittest.TestCase):
    def test_header_replaces_the_table_whole(self):
        text = render_nft("vet-store01")
        code = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
        self.assertEqual(code[0], "table inet sc_enclave {}")
        self.assertEqual(code[1], "delete table inet sc_enclave")
        self.assertEqual(code[2], "table inet sc_enclave {")
        self.assertEqual(len([ln for ln in code if ln.strip().startswith("chain ")]), 1)
        self.assertEqual(text.count("hook forward priority filter - 10; policy accept;"), 1)

    def test_vet_store01_lets_in_management_peers_and_acquire01_on_8443_only(self):
        rules = nft_rules(render_nft("vet-store01"))
        self.assertEqual(rules, [
            'iifname "eth0" ct status dnat ip saddr { 10.77.0.10/32 } accept',
            'iifname "eth0" ct status dnat ip saddr { 10.77.0.130/31, 10.77.0.132/30, 10.77.0.136/30 } accept',
            # the published port (before DNAT), not the container's
            'iifname "eth0" ct status dnat ip saddr 10.77.0.120 meta l4proto tcp ct original proto-dst 8443 accept',
            'iifname "eth0" ct status dnat log prefix "sc-enclave-dnat-reject: " reject with icmpx admin-prohibited',
        ])

    def test_tgta_import01_has_no_exception(self):
        rules = nft_rules(render_nft("tgta-import01"))
        self.assertEqual(rules, [
            'iifname "eth0" ct status dnat ip saddr { 10.77.0.10/32 } accept',
            'iifname "eth0" ct status dnat ip saddr { 10.77.0.140/30, 10.77.0.144/30, 10.77.0.148/31 } accept',
            'iifname "eth0" ct status dnat log prefix "sc-enclave-dnat-reject: " reject with icmpx admin-prohibited',
        ])

    def test_mgmt_only_host_has_no_enclave_rule(self):
        rules = nft_rules(render_nft("dmz-git01"))
        self.assertEqual(len(rules), 3)  # management, the one named flow, reject
        self.assertIn("{ 10.77.0.10/32 }", rules[0])
        self.assertIn("ip saddr 10.77.0.120 meta l4proto tcp ct original proto-dst 443 accept", rules[1])
        self.assertNotIn("10.77.0.12", rules[0])

    def test_every_rule_is_for_dnat_from_the_lab_nic_and_reject_comes_last(self):
        for host in ("vet-store01", "vet-git01", "dmz-git01", "acquire01", "tgta-import01", "tgta-pilot02"):
            rules = nft_rules(render_nft(host, nic="ens3"))
            for r in rules:
                self.assertTrue(r.startswith('iifname "ens3" ct status dnat '), (host, r))
            self.assertIn("reject with icmpx admin-prohibited", rules[-1], host)
            self.assertEqual(len([r for r in rules if "reject" in r]), 1, host)
            self.assertTrue(all("accept" in r for r in rules[:-1]), host)

    def test_a_named_flow_in_the_data_is_in_the_table(self):
        # The table is built from the same rows as the zones, never from a second list
        for r in load_all_vars()["lab_fw_exceptions"]:
            text = render_nft(r["to"])
            self.assertIn(f"proto-dst {r['port']} accept", text, r)

    def test_template_has_no_hand_listed_address(self):
        text = NFT_TPL.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"\b10\.77\.0\.\d+")
        self.assertIn("{% for __e in __exceptions %}", text)

    def test_unit_loads_after_firewalld_and_removes_the_table_on_stop(self):
        text = UNIT_TPL.read_text(encoding="utf-8")
        self.assertIn("After=firewalld.service", text)
        self.assertIn("Type=oneshot", text)
        self.assertIn("RemainAfterExit=yes", text)
        self.assertIn("ExecStart=/usr/sbin/nft -f {{ __nft_file }}", text)
        self.assertIn("ExecReload=/usr/sbin/nft -f {{ __nft_file }}", text)
        self.assertIn("ExecStop=-/usr/sbin/nft delete table inet sc_enclave", text)
        self.assertIn("WantedBy=multi-user.target", text)


class PublishedPortsPlaybookTest(unittest.TestCase):
    def on_tasks(self) -> list[dict]:
        on = next(t for t in load_firewall_play()["tasks"] if t.get("name") == "Zones and policies are written")
        return flat_tasks(on["block"])

    def off_tasks(self) -> list[dict]:
        off = next(t for t in load_firewall_play()["tasks"] if t.get("name") == "Zones and policies are removed")
        return flat_tasks(off["block"])

    def test_vars_split_management_from_the_enclave(self):
        v = load_firewall_play()["vars"]
        self.assertIn("__mgmt_sources", v["__peer_sources"])
        self.assertIn("__own_cidrs", v["__peer_sources"])
        self.assertIn("lab_fw_mgmt_only", v["__own_cidrs"])
        self.assertEqual(v["__nft_file"], NFT_FILE)
        self.assertEqual(v["__nft_unit_file"], NFT_UNIT_FILE)
        self.assertEqual(v["__mgmt_sources"], "{{ lab_mgmt_sources }}")

    def test_table_file_is_checked_before_it_is_written_and_loaded_after_the_zones(self):
        tasks = self.on_tasks()
        names = [t.get("name") for t in tasks]
        zones_ok = names.index("The zones hold what the data says")
        write = next(i for i, t in enumerate(tasks) if "ansible.builtin.template" in t and "sc-enclave.nft.j2" in str(t))
        self.assertGreater(write, zones_ok)  # the NIC is already in sc-lab
        tpl_args = tasks[write]["ansible.builtin.template"]
        self.assertEqual(tpl_args["dest"], "{{ __nft_file }}")
        self.assertEqual(tpl_args["validate"], "/usr/sbin/nft -c -f %s")  # a bad file never lands
        unit = next(i for i, t in enumerate(tasks) if "ansible.builtin.template" in t and "sc-enclave-nft.service.j2" in str(t))
        enable = next(i for i, t in enumerate(tasks) if "ansible.builtin.systemd_service" in t and "sc-enclave-nft" in str(t))
        self.assertLess(write, enable)
        self.assertLess(unit, enable)
        svc = tasks[enable]["ansible.builtin.systemd_service"]
        self.assertEqual((svc["enabled"], svc["state"]), (True, "started"))
        # --check on a host with no unit yet must not ask systemd for a unit that is not there
        self.assertIn("ansible_check_mode", tasks[enable]["when"])
        self.assertIn("__nft_unit_file_written is changed", tasks[enable]["when"])

    def test_second_run_changes_nothing_and_reload_only_when_the_file_changed(self):
        tasks = self.on_tasks()
        write = next(t for t in tasks if "ansible.builtin.template" in t and "sc-enclave.nft.j2" in str(t))
        self.assertEqual(write["register"], "__nft_written")
        started = next(t for t in tasks if "ansible.builtin.systemd_service" in t and t["ansible.builtin.systemd_service"].get("state") == "started" and "sc-enclave-nft" in str(t))
        self.assertEqual(started["register"], "__nft_unit")
        reload_ = next(t for t in tasks if "ansible.builtin.systemd_service" in t and t["ansible.builtin.systemd_service"].get("state") == "reloaded")
        self.assertIn("__nft_written is changed", reload_["when"])
        self.assertIn("__nft_unit is not changed", reload_["when"])  # a fresh start already loaded it
        # No handler reloads it: nothing else touches it on a plain re-run
        self.assertEqual([h["name"] for h in load_firewall_play()["handlers"]], ["Reload firewalld"])

    def test_off_form_stops_the_unit_deletes_the_table_and_the_files(self):
        tasks = self.off_tasks()
        stop = next(i for i, t in enumerate(tasks) if "ansible.builtin.systemd_service" in t and "sc-enclave-nft" in str(t))
        svc = tasks[stop]["ansible.builtin.systemd_service"]
        self.assertEqual((svc["enabled"], svc["state"]), (False, "stopped"))
        self.assertIn("exists", tasks[stop]["when"])  # no unit yet: nothing to stop
        delete = next(i for i, t in enumerate(tasks) if "delete" in str(t) and "sc_enclave" in str(t))
        files = [t["ansible.builtin.file"] for t in tasks if "ansible.builtin.file" in t]
        removed = [x for t in tasks if "ansible.builtin.file" in t for x in (t.get("loop") or [])]
        self.assertIn("{{ __nft_file }}", removed)
        self.assertIn("{{ __nft_unit_file }}", removed)
        self.assertTrue(all(f["state"] == "absent" for f in files))
        first_remove = next(i for i, t in enumerate(tasks) if "ansible.builtin.file" in t and "nft" in str(t))
        self.assertLess(stop, first_remove)
        self.assertLess(stop, delete)
        # Only when the table is there, so a second off run changes nothing
        self.assertIn("__nft_table.rc == 0", tasks[delete]["when"])

    def test_exempt_host_never_reaches_the_table_tasks(self):
        tasks = load_firewall_play()["tasks"]
        stop = next(i for i, t in enumerate(tasks) if t.get("ansible.builtin.meta") == "end_host")
        self.assertEqual(stop, 1)
        self.assertEqual(tasks[stop]["when"], "enclave_firewall_exempt | bool")
        self.assertIn("sc-enclave.nft.j2", yaml.safe_dump(tasks[stop + 1:]))  # it is in the play, below the exit
        self.assertNotIn("sc-enclave", yaml.safe_dump(tasks[:stop + 1]))

    def test_check_mode_works_where_firewalld_is_still_off(self):
        # Live finding 5: `--check --diff` died on a fresh image host because check mode
        # does not start firewalld. The assert and the config check now wait for a real run.
        tasks = flat_tasks(load_firewall_play()["tasks"])
        a = next(t for t in tasks if t.get("name") == "firewalld runs here")
        self.assertIn("not ansible_check_mode", a["when"])
        c = next(t for t in tasks if "--check-config" in str(t))
        self.assertIn("__fw.rc == 0", c["when"])


class PublishedPortsDocsTest(unittest.TestCase):
    def test_spec_and_policy_doc_name_the_second_table(self):
        spec = (ROOT / "docs" / "superpowers" / "specs" / "2026-11-27-p1-f0-s4-enclave-separation-design.md").read_text(encoding="utf-8")
        self.assertIn("Published container ports", spec)
        self.assertIn("sc_enclave", spec)
        self.assertIn("ct status dnat accept", spec)
        doc = POLICY_MD.read_text(encoding="utf-8")
        self.assertIn("sc_enclave", doc)
        self.assertIn("Published container ports", doc)


class IntakeDropCheck13Test(unittest.TestCase):
    """Live finding 8 (Task 8): check 13 asked acquire01 for 403 on every Nexus port. With the
    zones and the sc_enclave table on, acquire01 reaches 8443 only; the rest gets no answer."""

    def play_text(self) -> str:
        return (PLAY_DIR / "intake_drop_checks.yml").read_text(encoding="utf-8")

    def test_outsider_code_follows_the_store_hosts_zones(self):
        v = yaml.safe_load(self.play_text())[0]["vars"]
        code = v["__refused_code"]
        self.assertIn("'000'", code)
        self.assertIn("lab_enclave_firewall", code)
        self.assertIn("hostvars['vet-store01'].enclave_firewall_exempt", code)

    def test_check_13_expects_403_only_on_the_open_port(self):
        text = self.play_text()
        start = text.index("# ================= Check 13")
        end = text.index("- name: Checks passed", start)
        block = text[start:end]
        self.assertIn("__refused_code", block)
        self.assertIn(":8443/", block)  # the one port acquire01 may reach
        self.assertNotIn("expected 403 on all 11", block)


class ContainerSubnetDriftTest(unittest.TestCase):
    """Live finding 9 (Task 8): when a container starts with firewalld running, netavark puts
    its subnet in `trusted` at run time. Both zones accept, so nothing opens, but the zones
    assertion failed on dmz-git01. The play puts the subnets back in sc-containers."""

    def on_tasks(self) -> list[dict]:
        on = next(t for t in load_firewall_play()["tasks"] if t.get("name") == "Zones and policies are written")
        return flat_tasks(on["block"])

    def test_subnets_are_moved_back_before_the_zones_are_asserted(self):
        tasks = self.on_tasks()
        names = [t.get("name") for t in tasks]
        look = next(i for i, t in enumerate(tasks) if "--get-zone-of-source" in str(t))
        move = next(i for i, t in enumerate(tasks) if "--change-source" in str(t) and "sc-containers" in str(t))
        assert_ = names.index("The zones hold what the data says")
        self.assertLess(look, move)
        self.assertLess(move, assert_)

    def test_look_is_read_only_and_move_runs_only_for_a_subnet_elsewhere(self):
        tasks = self.on_tasks()
        look = next(t for t in tasks if "--get-zone-of-source" in str(t))
        self.assertIs(look["changed_when"], False)
        self.assertIs(look["check_mode"], False)
        self.assertEqual(look["loop"], "{{ __container_subnets }}")
        move = next(t for t in tasks if "--change-source" in str(t) and "sc-containers" in str(t))
        self.assertIn("!= 'sc-containers'", move["when"])
        self.assertIn("not ansible_check_mode", str(look.get("when", "")) + str(move.get("when", "")))


class IntakeReachAc8Test(unittest.TestCase):
    """Live finding 10 (Task 8): AC8 asked acquire01's job container for 403 from caddy-nexus on
    443, 5002 and 5003. With the zones on the firewall refuses those ports first (no answer)."""

    def test_ac8_expects_the_firewalls_answer(self):
        text = (PLAY_DIR / "intake_reach_checks.yml").read_text(encoding="utf-8")
        v = yaml.safe_load(text)[0]["vars"]
        self.assertIn("'000'", v["__refused_code"])
        self.assertIn("lab_enclave_firewall", v["__refused_code"])
        self.assertIn("hostvars['vet-store01'].enclave_firewall_exempt", v["__refused_code"])
        start = text.index("- name: AC8 | caddy-nexus gives no answer")
        block = text[start:text.index("- name: Port table | TCP connects", start)]
        self.assertIn("[__refused_code]", block)
        self.assertNotIn("== ['403']", block)


class RouteProbeVarsTest(unittest.TestCase):
    """Live finding 11 (Task 8): the route play delegates to vet-store01, but a delegated task
    still reads variables as the play host (acquire01). nexus_network is a vet-store01 var."""

    def test_nexus_network_is_read_from_the_store_host(self):
        text = (PLAY_DIR / "enclave_checks.yml").read_text(encoding="utf-8")
        self.assertIn("nexus_network", (ROOT / "lab" / "inventory" / "group_vars" / "nexus_hosts.yml").read_text(encoding="utf-8"))
        uses = [ln for ln in text.splitlines() if "nexus_network" in ln and not ln.lstrip().startswith("#")]
        self.assertEqual(len(uses), 1, uses)
        self.assertIn("hostvars[__store].nexus_network", uses[0])


class RouteProbeNamesTest(unittest.TestCase):
    """Live finding 12 (Task 8): set_fact beats task vars, and facts last for the whole run.
    tasks/enclave_probe.yml sets __rows on acquire01, so the route play's own `vars: __rows`
    was ignored and it judged the wrong table."""

    def test_route_play_does_not_reuse_a_fact_name_from_the_probe_tasks(self):
        probe = yaml.safe_load((PLAY_DIR / "tasks" / "enclave_probe.yml").read_text(encoding="utf-8"))
        facts = {k for t in probe if "ansible.builtin.set_fact" in t for k in t["ansible.builtin.set_fact"]}
        self.assertIn("__rows", facts)
        plays = yaml.safe_load((PLAY_DIR / "enclave_checks.yml").read_text(encoding="utf-8"))
        route = next(p for p in plays if "route" in (p.get("tags") or []))
        used = set()
        for t in flat_tasks(route["tasks"]):
            used |= set((t.get("vars") or {}).keys())
        used |= set((route.get("vars") or {}).keys())
        self.assertEqual(used & facts, set(), "a task var named like a fact set earlier in the run is ignored")


if __name__ == "__main__":
    unittest.main()
