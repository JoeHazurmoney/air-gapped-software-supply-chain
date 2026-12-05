"""Tests for bin/manifest_edit.py (story P1-F1-S8).

    python3 -m unittest discover -s tests -v       # in lab/seed/release

The main test runs on the real target A manifest, because its comments are what must survive.
"""
import os
import sys
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bin"))
import manifest_edit as me  # noqa: E402

# A frozen copy of the manifests seed's target-a.yaml. The release project holds only its own files,
# so the tests can't read the manifests seed in CI.
TARGET_A = os.path.join(HERE, "fixtures", "target-a.yaml")
IMAGE, RPM, OCP = "gitlab-runner-image", "gitlab-runner-rpm", "ocp-operators"
OCP_OLD = "sha256:3fe5bd1af7d48416025234ad02f549b0e16e68032aa08d6a631cbbb1ee6662c3"
OCP_NEW = "sha256:" + "ab" * 32

SMALL = """\
# top comment
system: demo-system
owner: demo-team
entries:
  # why the runner is pinned
  - catalog: runner-rpm   # trailing note
    pinned: 1.0.0  # keep until the fleet is patched
    notes: hand-written

  - catalog: runner-image
    pinned: "v1.0.0"
  - catalog: tool-image
    pinned: '2.0'
  - catalog: base-os
    channel: {arch: x86_64, errata: [security]}
"""


def read_target():
    with open(TARGET_A, encoding="utf-8", newline="") as fh:
        return fh.read()


def comments(text):
    return [line for line in text.splitlines() if line.lstrip().startswith("#")]


def parsed(text):
    return yaml.safe_load(text)


class MovePin(unittest.TestCase):
    def test_pin_move_keeps_comments_and_other_entries(self):
        text = read_target()
        for cid, old, new in ((IMAGE, "v19.6.1", "v19.7.0"), (RPM, "19.6.1", "19.7.0"),
                              (OCP, OCP_OLD, OCP_NEW)):
            with self.subTest(entry=cid):
                out = me.move_pin(text, cid, old, new)
                self.assertEqual(comments(out), comments(text))
                want = parsed(text)
                for entry in want["entries"]:
                    if entry["catalog"] == cid:
                        entry["pinned"] = new
                self.assertEqual(parsed(out), want)
                changed = [(a, b) for a, b in zip(text.splitlines(), out.splitlines()) if a != b]
                self.assertEqual(len(changed), 1)
                self.assertEqual(len(out.splitlines()), len(text.splitlines()))

    def test_quoted_pin_stays_quoted(self):
        out = me.move_pin(SMALL, "runner-image", "v1.0.0", "v1.1.0")
        self.assertIn('    pinned: "v1.1.0"\n', out)
        out = me.move_pin(SMALL, "tool-image", "2.0", "2.1")
        self.assertIn("    pinned: '2.1'\n", out)
        self.assertEqual(parsed(out)["entries"][2]["pinned"], "2.1")

    def test_plain_pin_that_reads_as_a_number_gets_quotes(self):
        out = me.move_pin(SMALL.replace("pinned: 1.0.0", "pinned: 1.0"), "runner-rpm", "1.0", "1.1")
        self.assertEqual(parsed(out)["entries"][0]["pinned"], "1.1")

    def test_inline_comment_and_blank_line_stay(self):
        out = me.move_pin(SMALL, "runner-rpm", "1.0.0", "1.2.0")
        self.assertIn("    pinned: 1.2.0  # keep until the fleet is patched\n", out)
        self.assertIn("  - catalog: runner-rpm   # trailing note\n", out)
        self.assertEqual(comments(out), comments(SMALL))
        self.assertEqual(out.count("\n\n"), SMALL.count("\n\n"))

    def test_missing_entry_raises(self):
        with self.assertRaises(me.EditError) as cm:
            me.move_pin(SMALL, "no-such-entry", "1", "2")
        self.assertEqual(cm.exception.code, "NOT_RESOLVED")

    def test_entry_listed_twice_raises(self):
        twice = SMALL + "  - catalog: runner-rpm\n    pinned: 1.0.0\n"
        with self.assertRaises(me.EditError):
            me.move_pin(twice, "runner-rpm", "1.0.0", "1.1.0")

    def test_flow_style_duplicate_is_not_missed(self):
        flow = SMALL + "  - {catalog: runner-rpm, pinned: 1.0.0}\n"
        with self.assertRaises(me.EditError):
            me.move_pin(flow, "runner-rpm", "1.0.0", "1.1.0")

    def test_flow_style_entry_is_refused(self):
        flow = SMALL.replace("  - catalog: base-os\n    channel: {arch: x86_64, errata: [security]}\n",
                             "  - {catalog: base-os, pinned: 3.0}\n")
        with self.assertRaises(me.EditError):
            me.move_pin(flow, "base-os", "3.0", "3.1")

    def test_stale_old_value_raises(self):
        with self.assertRaises(me.EditError):
            me.move_pin(SMALL, "runner-rpm", "0.9.0", "1.1.0")

    def test_channel_entry_has_no_pin_to_move(self):
        with self.assertRaises(me.EditError):
            me.move_pin(SMALL, "base-os", "1", "2")

    def test_pin_of_the_next_entry_is_not_touched(self):
        # base-os has no pin, and the entries after it must not be read as its own.
        text = SMALL.replace("  - catalog: base-os\n    channel: {arch: x86_64, errata: [security]}\n", "")
        text = "\n".join(text.splitlines()[:4]) + "\n  - catalog: base-os\n    channel: {}\n" + \
               "  - catalog: tool-image\n    pinned: '2.0'\n"
        with self.assertRaises(me.EditError):
            me.move_pin(text, "base-os", "2.0", "2.1")

    def test_crlf_file_stays_crlf(self):
        crlf = SMALL.replace("\n", "\r\n")
        out = me.move_pin(crlf, "runner-rpm", "1.0.0", "1.2.0")
        self.assertEqual(out.count("\n"), out.count("\r\n"))
        self.assertIn("pinned: 1.2.0  # keep until the fleet is patched\r\n", out)

    def test_quote_character_in_a_quoted_pin_is_refused(self):
        with self.assertRaises(me.EditError):
            me.move_pin(SMALL, "runner-image", "v1.0.0", 'v1"x')


class OwnerEdits(unittest.TestCase):
    def test_owner_edits_found(self):
        bot = me.move_pin(SMALL, "runner-rpm", "1.0.0", "1.2.0")
        branch = bot.replace("pinned: 1.2.0", "pinned: 1.0.0")  # the owner takes the move out
        self.assertEqual(me.owner_edits(bot, branch),
                         {"runner-rpm": {"catalog": "runner-rpm", "pinned": "1.0.0", "notes": "hand-written"}})

    def test_no_edits_is_empty(self):
        self.assertEqual(me.owner_edits(SMALL, SMALL), {})

    def test_comment_and_order_changes_are_not_edits(self):
        branch = SMALL.replace("# why the runner is pinned", "# new words")
        self.assertEqual(me.owner_edits(SMALL, branch), {})

    def test_added_and_removed_entries(self):
        branch = SMALL.replace("  - catalog: tool-image\n    pinned: '2.0'\n", "") + \
            "  - catalog: extra\n    pinned: 9.9\n"
        edits = me.owner_edits(SMALL, branch)
        self.assertEqual(edits, {"tool-image": None, "extra": {"catalog": "extra", "pinned": 9.9}})


class ApplyOwnerEdits(unittest.TestCase):
    def test_reverted_pin_is_a_one_line_edit(self):
        bot = me.move_pin(SMALL, "runner-rpm", "1.0.0", "1.2.0")
        edits = {"runner-rpm": {"catalog": "runner-rpm", "pinned": "1.0.0", "notes": "hand-written"}}
        fresh = me.move_pin(SMALL, "runner-rpm", "1.0.0", "1.3.0")  # next run, a newer pin
        out = me.apply_owner_edits(fresh, edits)
        self.assertEqual(out, SMALL)
        self.assertEqual(me.owner_edits(bot, out), edits)

    def test_changed_entry_is_replaced_and_others_stay(self):
        edits = {"base-os": {"catalog": "base-os", "channel": {"arch": "aarch64"}, "notes": "arm only"}}
        out = me.apply_owner_edits(SMALL, edits)
        self.assertIn("  - catalog: base-os\n    channel: {arch: aarch64}\n    notes: arm only\n", out)
        self.assertEqual(comments(out), comments(SMALL))
        self.assertEqual(me.owner_edits(SMALL, out), edits)

    def test_removed_entry_stays_removed(self):
        out = me.apply_owner_edits(SMALL, {"tool-image": None})
        self.assertNotIn("tool-image", out)
        self.assertEqual(sorted(me.owner_edits(SMALL, out)), ["tool-image"])
        self.assertIn("# why the runner is pinned", out)

    def test_removing_an_entry_the_bot_dropped_is_fine(self):
        gone = me.apply_owner_edits(SMALL, {"tool-image": None})
        self.assertEqual(me.apply_owner_edits(gone, {"tool-image": None}), gone)

    def test_added_entry_goes_after_the_last_one(self):
        edit = {"catalog": "extra", "pinned": "9.9", "channel": {}}
        out = me.apply_owner_edits(SMALL, {"extra": edit})
        self.assertTrue(out.endswith("  - catalog: extra\n    pinned: '9.9'\n    channel: {}\n"))
        self.assertEqual(parsed(out)["entries"][-1], edit)

    def test_added_entry_after_a_file_with_no_final_newline(self):
        out = me.apply_owner_edits(SMALL.rstrip("\n"), {"extra": {"catalog": "extra", "pinned": "1"}})
        self.assertEqual(parsed(out)["entries"][-1], {"catalog": "extra", "pinned": "1"})

    def test_real_manifest_round_trip(self):
        text = read_target()
        bot = me.move_pin(text, IMAGE, "v19.6.1", "v19.7.0")
        branch = bot.replace("pinned: v19.7.0", "pinned: v19.6.1")
        edits = me.owner_edits(bot, branch)
        self.assertEqual(edits, {IMAGE: {"catalog": IMAGE, "pinned": "v19.6.1"}})
        self.assertEqual(me.apply_owner_edits(bot, edits), text)


if __name__ == "__main__":
    unittest.main()
