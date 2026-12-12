"""Deep of Night depth goals (options phase 3) and the mixed-mode defeat-flag diagnostic.

Dev AP venv: python -I -B tools/test_deep_goals.py <Archipelago-src> [<apworld parent dir or .apworld>]
Generates solo worlds from the source world; no game needed.
"""
import asyncio
import inspect
import logging
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, sys.argv.pop(1))
APWORLD = Path(sys.argv.pop(1)) if len(sys.argv) > 1 else ROOT / "apworld"
os.environ["AP_TEST_WORLDS"] = "generic"
os.environ["SKIP_REQUIREMENTS_UPDATE"] = "1"
import Utils
Utils.user_path.cached_path = Utils.local_path()
import worlds
worlds.__path__.insert(0, str(APWORLD.resolve()))
from Options import OptionError
from test.general import setup_multiworld
from worlds.nightreign import DEPTH_ITEM, NightreignWorld, client

logging.disable(logging.WARNING)
ONLY_DEPTH = {"deep_of_night": "only", "deep_of_night_goal": "depth", "deep_of_night_start_depth": 1,
              "deep_of_night_depth_limit": 3, "deep_of_night_goal_depth": 5}


def world(**options):
    multi = setup_multiworld(NightreignWorld, options=options, seed=7)
    return multi, multi.worlds[1]


def depth_items(multi):
    return sum(1 for item in multi.itempool if item.name == DEPTH_ITEM and item.player == 1)


def depth_won(multi, n):
    return any(loc.name.endswith(f"Depth Won: {n}") for loc in multi.get_locations(1))


class DepthGoal(unittest.TestCase):
    def test_progressive_items_raise_the_limit_to_the_target(self):
        multi, w = world(**ONLY_DEPTH)
        dn = w.fill_slot_data()["deep_of_night"]
        self.assertEqual((dn["start_depth"], dn["depth_limit"], dn["goal_depth"]), (1, 5, 5))
        self.assertEqual(depth_items(multi), 4)  # Depths 2-5
        self.assertTrue(depth_won(multi, 5))
        self.assertTrue(multi.can_beat_game(multi.get_all_state(False)))

    def test_rating_raises_the_limit_without_depth_items(self):
        multi, w = world(**ONLY_DEPTH, deep_of_night_depth_model="ap_rating")
        dn = w.fill_slot_data()["deep_of_night"]
        self.assertEqual((dn["depth_limit"], dn["goal_depth"]), (5, 5))
        self.assertEqual(depth_items(multi), 0)

    def test_fixed_depth_below_the_target_explains_both_fixes(self):
        with self.assertRaises(OptionError) as caught:
            world(**dict(ONLY_DEPTH, deep_of_night_depth_model="fixed", deep_of_night_start_depth=2,
                         deep_of_night_goal_depth=4))
        text = str(caught.exception)
        for words in ("Target Depth 4", "Fixed depth", "Depth 2", "Starting Depth and Deepest Depth to 4",
                      "Progressive Depth items or AP rating"):
            self.assertIn(words, text)

    def test_fixed_depth_at_or_past_the_target_needs_one_win_there(self):
        multi, w = world(**dict(ONLY_DEPTH, deep_of_night_depth_model="fixed", deep_of_night_start_depth=4,
                                deep_of_night_depth_limit=4, deep_of_night_goal_depth=2))
        dn = w.fill_slot_data()["deep_of_night"]
        self.assertEqual((dn["start_depth"], dn["depth_limit"], dn["goal_depth"]), (4, 4, 4))

    def test_other_goals_and_modes_keep_the_limit(self):
        for options in (dict(ONLY_DEPTH, deep_of_night_goal="wins"), dict(ONLY_DEPTH, deep_of_night="mixed")):
            _, w = world(**options)
            self.assertEqual(w.fill_slot_data()["deep_of_night"]["depth_limit"], 3, options)


class MixedFlagDiagnostic(unittest.TestCase):
    """The companion only logs; it never awards a check from this path."""

    def setUp(self):
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, logging.WARNING)

    def run_note(self, ctx, state, is_don, won, st, exped):
        asyncio.run(client.NightreignContext.note_boss_flags(ctx, state, is_don, won, st, exped))

    def don_line(self, ctx, steps):
        state = {}
        with self.assertLogs(client.logger, "INFO") as logs:
            for is_don, won, exped in steps:
                self.run_note(ctx, state, is_don, won, {}, exped)
            client.logger.info("end")
        return [l for l in logs.output if "Deep of Night win" in l], state

    def test_baseline_then_win_reports_newly_set_flags(self):
        replies = iter(["100=0,101=1,102=0", "100=1,101=1,102=0"])

        async def dll(path):
            self.assertTrue(path.startswith("/flags?ids=100,101,102"))
            return next(replies)

        ctx = SimpleNamespace(slot_data={"boss_flags": [100, 101, 102]}, dll=dll)
        state = {}
        with self.assertLogs(client.logger, "INFO") as logs:
            self.run_note(ctx, state, None, False, {}, 7)
            self.assertEqual(state["boss_flags_seen"], [101])
            self.run_note(ctx, state, True, True, {"target_name": "Gaping Jaw"}, 8)
            client.logger.info("end")
        self.assertEqual(state["boss_flags_seen"], [100, 101])
        line = next(l for l in logs.output if "Deep of Night win" in l)
        self.assertIn("target Gaping Jaw", line)
        self.assertIn("newly set: [100]", line)

    def test_normal_runs_refresh_the_baseline_silently(self):
        replies = iter(["100=0", "100=1", "100=1"])

        async def dll(path):
            return next(replies)

        ctx = SimpleNamespace(slot_data={"boss_flags": [100]}, dll=dll)
        state = {}
        with self.assertLogs(client.logger, "INFO") as logs:
            self.run_note(ctx, state, None, False, {}, 3)
            self.run_note(ctx, state, False, True, {}, 4)  # a normal expedition set the flag
            self.run_note(ctx, state, True, True, {}, 5)
        line = next(l for l in logs.output if "Deep of Night win" in l)
        self.assertIn("target not identified", line)
        self.assertIn("newly set: none", line)

    def test_missed_first_reading_is_inconclusive_not_none(self):
        replies = iter([None, "100=1"])

        async def dll(path):
            return next(replies)

        lines, _ = self.don_line(SimpleNamespace(slot_data={"boss_flags": [100]}, dll=dll),
                                 [(None, False, 3), (True, True, 4)])
        self.assertEqual(len(lines), 1)
        self.assertIn("inconclusive", lines[0])
        self.assertNotIn("none", lines[0])

    def test_failed_read_after_the_win_is_inconclusive(self):
        replies = iter(["100=0", None])

        async def dll(path):
            return next(replies)

        lines, state = self.don_line(SimpleNamespace(slot_data={"boss_flags": [100]}, dll=dll),
                                     [(None, False, 3), (True, True, 4)])
        self.assertIn("could not be read; result inconclusive", lines[0])
        self.assertNotIn("boss_flags_seen", state)

    def test_stale_baseline_is_not_compared(self):
        # A normal run (4) ended but its reading failed; the old baseline from 3 must not be blamed on run 5.
        replies = iter(["100=0", None, "100=1"])

        async def dll(path):
            return next(replies)

        lines, _ = self.don_line(SimpleNamespace(slot_data={"boss_flags": [100]}, dll=dll),
                                 [(None, False, 3), (False, True, 4), (True, True, 5)])
        self.assertIn("inconclusive", lines[0])

    def test_retried_baseline_makes_the_next_win_conclusive(self):
        replies = iter([None, "100=0", "100=1"])

        async def dll(path):
            return next(replies)

        # first read fails, the retry at the same count succeeds, then the win at the next count
        lines, _ = self.don_line(SimpleNamespace(slot_data={"boss_flags": [100]}, dll=dll),
                                 [(None, False, 3), (None, False, 3), (True, True, 4)])
        self.assertIn("newly set: [100]", lines[0])

    def test_companion_retries_a_missing_baseline_while_the_count_is_unchanged(self):
        src = inspect.getsource(client)
        self.assertIn('state.get("boss_flags_exped") != exped:', src)
        self.assertIn("await self.note_boss_flags(state, None, False, st, exped)  # retry a missed baseline", src)


if __name__ == "__main__":
    unittest.main()
