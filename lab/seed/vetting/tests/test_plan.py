"""Tests for the drop selection and config in bin/vet_drops.py (story P1-F4-S1).

    python -m unittest discover -s tests -v       # in lab/seed/vetting
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import vet_drops as vd  # noqa: E402


def loaded(*names, **others):
    out = {n: {"status": "loaded"} for n in names}
    out.update({n: {"status": s} for n, s in others.items()})
    return out


def cfg(**env):
    return vd.Config.from_env(env)


class SelectTests(unittest.TestCase):
    def test_selects_loaded_unvetted_in_name_order(self):
        led = loaded("drop-20261125-92-raw", "drop-20261125-91-raw", "drop-20261125-93-oci")
        self.assertEqual(vd.select(led, {"drop-20261125-93-oci"}, cfg()),
                         ["drop-20261125-91-raw", "drop-20261125-92-raw"])

    def test_feed_drops_are_selected_first(self):
        led = loaded("drop-20261125-91-raw", "drop-20261125-95-feed", "drop-20261125-92-oci",
                     "drop-20261125-93-feed")
        self.assertEqual(vd.select(led, set(), cfg()),
                         ["drop-20261125-93-feed", "drop-20261125-95-feed", "drop-20261125-91-raw",
                          "drop-20261125-92-oci"])

    def test_again_is_unchanged_by_the_feed_rule(self):
        led = loaded("drop-20261125-91-raw", "drop-20261125-95-feed")
        self.assertEqual(vd.select(led, set(), cfg(VET_AGAIN="drop-20261125-91-raw")), ["drop-20261125-91-raw"])

    def test_skips_rejected_expired_stray(self):
        led = {"drop-20261125-91-raw": {"status": "rejected"},
               "drop-20261125-92-raw": {"status": "expired-unsealed"},
               "drop-20261125-93-raw": {"status": "stray"},
               "drop-20261125-94-raw": {"status": "loaded"}}
        self.assertEqual(vd.select(led, set(), cfg()), ["drop-20261125-94-raw"])

    def test_skips_catalog_drops(self):
        led = loaded("drop-20261125-91-catalog", "drop-20261125-92-raw")
        self.assertEqual(vd.select(led, set(), cfg()), ["drop-20261125-92-raw"])

    def test_skips_before_vet_from(self):
        led = loaded("drop-20261124-90-raw", "drop-20261125-91-raw")
        self.assertEqual(vd.select(led, set(), cfg(VET_FROM="20261125")), ["drop-20261125-91-raw"])

    def test_old_numeric_names_selected(self):
        led = loaded("drop-20261101-3", "drop-20261101-12")
        self.assertEqual(vd.select(led, set(), cfg()), ["drop-20261101-12", "drop-20261101-3"])

    def test_again_picks_one_even_if_vetted(self):
        led = loaded("drop-20261125-91-raw", "drop-20261125-92-raw")
        c = cfg(VET_AGAIN="drop-20261125-91-raw")
        self.assertEqual(vd.select(led, {"drop-20261125-91-raw"}, c), ["drop-20261125-91-raw"])

    def test_again_not_loaded_is_bad_config(self):
        for led in ({"drop-20261125-91-raw": {"status": "rejected"}}, {}):
            with self.assertRaises(vd.ConfigError) as cm:
                vd.select(led, set(), cfg(VET_AGAIN="drop-20261125-91-raw"))
            self.assertEqual(cm.exception.code, "BAD_CONFIG")

    def test_again_catalog_drop_is_bad_config(self):
        led = loaded("drop-20261125-91-catalog")
        with self.assertRaises(vd.ConfigError) as cm:
            vd.select(led, set(), cfg(VET_AGAIN="drop-20261125-91-catalog"))
        self.assertEqual(cm.exception.code, "BAD_CONFIG")


class ConfigTests(unittest.TestCase):
    def test_defaults(self):
        c = cfg()
        self.assertEqual((c.dry_run, c.again, c.since), (False, None, None))
        c = cfg(VET_DRY_RUN="", VET_AGAIN="", VET_FROM="")
        self.assertEqual((c.dry_run, c.again, c.since), (False, None, None))

    def test_dry_run_true(self):
        self.assertTrue(cfg(VET_DRY_RUN="true").dry_run)

    def test_bad_vet_from_is_bad_config(self):
        for bad in ("2026", "2026-11-25", "abcdefgh", "202611251"):
            with self.assertRaises(vd.ConfigError) as cm:
                cfg(VET_FROM=bad)
            self.assertEqual(cm.exception.code, "BAD_CONFIG")

    def test_bad_dry_run_is_bad_config(self):
        with self.assertRaises(vd.ConfigError) as cm:
            cfg(VET_DRY_RUN="yes")
        self.assertEqual(cm.exception.code, "BAD_CONFIG")

    def test_wait_hours_default_and_bad_value(self):
        self.assertEqual(cfg().wait_hours, 168)
        self.assertEqual(cfg(VET_CATALOG_WAIT_HOURS="").wait_hours, 168)
        self.assertEqual(cfg(VET_CATALOG_WAIT_HOURS="24").wait_hours, 24)
        for bad in ("soon", "-1", "1.5", "1 2", "١"):
            with self.assertRaises(vd.ConfigError) as cm:
                cfg(VET_CATALOG_WAIT_HOURS=bad)
            self.assertEqual(cm.exception.code, "BAD_CONFIG", bad)

    def test_drop_key_compares_ids_as_numbers(self):
        self.assertLess(vd.drop_key("drop-20261126-9-rpm"), vd.drop_key("drop-20261126-10-rpm"))
        self.assertEqual(vd.drop_key("drop-20261126-10-catalog"), ("20261126", 10))
        self.assertLess(vd.drop_key("drop-20261125-99-raw"), vd.drop_key("drop-20261126-1"))

    def test_bad_again_is_bad_config(self):
        with self.assertRaises(vd.ConfigError):
            cfg(VET_AGAIN="../x")


if __name__ == "__main__":
    unittest.main()
