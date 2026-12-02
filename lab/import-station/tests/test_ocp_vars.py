"""The ocp-load wrapper's memory cap comes from the spike's measured numbers (P1-F8-S5, #176).

Until now nothing tied the typed value in the inventory to the spike's facts. If one is edited and
not the other, the cap no longer matches what was measured, and oc-mirror can be killed on a live host.
"""
import os
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
VARS = os.path.join(HERE, "..", "..", "inventory", "group_vars", "target_stores.yml")
FACTS = os.path.join(HERE, "fixtures", "ocp", "FACTS.yaml")


def _load(path):
    with open(path, encoding="utf-8") as handle:
        return yaml.safe_load(handle)


class OcpMemoryCapTest(unittest.TestCase):
    def test_memory_cap_matches_the_spike_facts(self):
        self.assertEqual(_load(VARS)["ocp_load_memory_mb"], _load(FACTS)["memory_cap_mb"])

    def test_memory_cap_is_the_peak_plus_300_rounded_up(self):
        facts = _load(FACTS)
        cap = facts["memory_cap_mb"]
        self.assertGreaterEqual(cap, facts["memory_peak_mb"] + 300)
        self.assertEqual(cap % 100, 0)


if __name__ == "__main__":
    unittest.main()
