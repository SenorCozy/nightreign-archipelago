"""0.0.123: quit-outs (quit to title or desktop mid-run) in the result history, and Deep of Night ap_rating.

Live 0.0.122 (smoke-122): a quit to the title mid-expedition is not counted by the game (expeditions stayed 0), so
nothing reached /results. JP (Nov 28): record it as "quit out (Day N, kills)" and count it as a loss at that day for
the ap_rating depth model.
Dev AP venv: python -I -B tools/test_quit_outs.py <Archipelago-src> [<apworld parent dir or .apworld>]
Offline: fake DLL, temp state folder (NIGHTREIGN_AP_DIR), no game or room.
"""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, sys.argv.pop(1))
APWORLD = Path(sys.argv.pop(1)) if len(sys.argv) > 1 else ROOT / "apworld"
os.environ.update(NIGHTREIGN_AP_DIR=tempfile.mkdtemp(prefix="nrquit-"), AP_TEST_WORLDS="generic",
                  SKIP_REQUIREMENTS_UPDATE="1")
import Utils
Utils.user_path.cached_path = Utils.local_path()
import worlds
worlds.__path__.insert(0, str(APWORLD.resolve()))
from worlds.nightreign import ITEM_TABLE, NightreignWorld, client, deepnight
worlds.network_data_package["games"][NightreignWorld.game] = NightreignWorld.get_data_package_data()

assert Path(client.__file__).resolve().is_relative_to(APWORLD.resolve()), client.__file__
HOLD, FIELD, TUTORIAL = "m10_00_00_00", "m60_42_36_00", "m60_45_39_00"
DN = {"mode": "mixed", "depth_model": "ap_rating", "start_depth": 1, "depth_limit": 5, "depth_floor": False,
      "loss_penalty": "vanilla", "depth_item": ITEM_TABLE["Progressive Depth"], "access_item": ITEM_TABLE["Deep of Night"],
      "ratings": [0, 1000, 2000, 4000, 6000]}


class Fake:
    def __init__(self):
        self.stats = {"ok": True, "kills": 0, "great_kills": 0, "session_won": 0, "session_mode": 0,
                      "expeditions": 4, "wins": 1, "life_kills": 100, "life_kills_depths": 0}
        self.map = HOLD
        self.concealment = set()

    async def dll(self, path):
        if path == "/stats":
            return json.dumps(self.stats)
        if path == "/level":
            return '{"ok":true,"level":1,"runes":0}'
        if path == "/player":
            return json.dumps({"hp": 500, "max_hp": 500, "map": self.map}) if self.map else None
        if path.startswith("/deepnight"):
            return '{"ok":true,"bypass":true,"depth":%s}' % path.split("depth=")[1]
        if path.startswith("/flags?ids="):
            return ",".join(f"{i}={int(int(i) in self.concealment)}" for i in path.split("=", 1)[1].split(","))
        return '{"ok":true}'


class QuitOutTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="nrquit-")))
        self.enterContext(patch.object(client, "INSTALL_DIR", self.dir))
        self.fake = Fake()
        self.ctx = self.new_ctx()

    def new_ctx(self, dn=None):
        ctx = client.NightreignContext(None, None)
        ctx.dll = self.fake.dll
        ctx.items_received = []
        ctx.slot_data = {"deep_of_night": dn} if dn else {}
        ctx.overlay_queue = []
        ctx.server_seed_name, ctx.slot, ctx.team = "quit-seed", 1, 0

        async def send_msgs(msgs):
            pass
        ctx.send_msgs = send_msgs
        return ctx

    async def sync(self, day=1, dn=None, ctx=None):
        ctx = ctx or self.ctx
        name = client.context_save(ctx)
        state = client.load_state(name)
        c = state.setdefault("counters", {})
        await ctx.sync_stats(state, c, dn, day)
        client.save_state(name, state)
        return state

    def history(self):
        return client.load_state(client.context_save(self.ctx)).get(deepnight.HISTORY_KEY, [])

    async def run_then(self, where, day=2, kills=37, great=2, dn=None, mode=0):
        """Hold -> field (kills, a day) -> where, with the game's expedition counter unchanged."""
        self.fake.map = HOLD
        await self.sync(dn=dn)
        self.fake.map = FIELD
        self.fake.stats.update(session_mode=mode, kills=kills // 2)
        await self.sync(1, dn)
        self.fake.stats.update(kills=kills, great_kills=great)
        await self.sync(day, dn)
        self.fake.map = where
        self.fake.stats.update(session_mode=0)

    async def test_quit_to_title_then_continue_records_a_quit_out(self):
        await self.run_then(None, day=2)  # title screen: no character, nothing recorded yet
        await self.sync(2)
        self.assertEqual(self.history(), [])
        self.fake.map = HOLD  # Continue
        await self.sync(2)
        self.assertEqual(self.history(), [])  # confirmed on the next pass
        with self.assertLogs(client.logger, "INFO") as logs:
            await self.sync(2)
        h = self.history()
        self.assertEqual(len(h), 1)
        e = h[0]
        self.assertEqual((e["quit"], e["won"], e["don"], e["day"], e["kills"], e["great_kills"]),
                         (1, False, False, 2, 37, 2))
        self.assertNotIn("n", e)
        line = deepnight.describe(e)
        self.assertIn("Expedition: quit out (Day 2, 37 felled / 2 great)", line)
        self.assertTrue(line.startswith("Q1 "))
        self.assertIn("quit out", "\n".join(logs.output))
        for _ in range(3):  # staying in the Hold: no duplicate
            await self.sync(2)
        self.assertEqual(len(self.history()), 1)

    async def test_quit_to_desktop_recorded_at_the_next_launch(self):
        await self.run_then(None, day=3, kills=80)
        self.fake.map = None  # game closed; a new companion connects later
        self.ctx = self.new_ctx()
        await self.sync()
        self.assertEqual(self.history(), [])
        self.fake.map = HOLD  # next launch, Continue: Hold, the counter still 4
        await self.sync()
        await self.sync()
        h = self.history()
        self.assertEqual([(e.get("quit"), e["day"], e["kills"]) for e in h], [(1, 3, 80)])

    async def test_normal_end_is_not_a_quit_out(self):
        await self.run_then(FIELD, day=2)
        self.fake.stats.update(expeditions=5)  # results screen, still on the field map
        await self.sync(2)
        self.fake.map = HOLD
        for _ in range(3):
            await self.sync(1)
        h = self.history()
        self.assertEqual([(e.get("n"), e.get("quit")) for e in h], [(5, None)])

    async def test_counter_rising_on_the_first_hold_pass_is_a_normal_end(self):
        await self.run_then(HOLD, day=1)
        await self.sync(1)  # first Hold pass: not yet a quit
        self.fake.stats.update(expeditions=5)
        await self.sync(1)
        await self.sync(1)
        self.assertEqual([(e.get("n"), e.get("quit")) for e in self.history()], [(5, None)])

    async def test_new_game_tutorial_field_map_is_not_an_expedition(self):
        self.fake.map = TUTORIAL  # New Game: the tutorial is an m6 map before the Hold
        await self.sync()
        await self.sync()
        self.fake.map = HOLD
        for _ in range(3):
            await self.sync()
        self.assertEqual(self.history(), [])

    async def test_two_quits_and_a_loss_numbered_and_summarised(self):
        await self.run_then(HOLD, day=1, kills=10)
        await self.sync()
        await self.sync()
        await self.run_then(HOLD, day=2, kills=20)
        await self.sync()
        await self.sync()
        self.fake.map = FIELD
        await self.sync()
        self.fake.stats.update(expeditions=5)
        await self.sync()
        h = self.history()
        self.assertEqual([(e.get("n"), e.get("quit")) for e in h], [(None, 1), (None, 2), (5, None)])
        self.assertEqual(h[2].get("missed"), None)  # a quit-out never makes the next run look "missed"
        sm = deepnight.summary(h)
        self.assertEqual((sm["runs"], sm["wins"], sm["quits"]), (3, 0, 2))
        with self.assertLogs(client.logger, "INFO") as logs:
            self.assertTrue(client.NightreignCommandProcessor._cmd_results(type("P", (), {"ctx": self.ctx})(), "10"))
        out = "\n".join(logs.output)
        self.assertIn("2 quit out", out)
        self.assertIn("Q2 ", out)
        self.assertIn("#5 ", out)

    async def test_record_result_dedup_keys(self):
        state = {}
        q = deepnight.make_quit_entry(1, False, None, 1, 0, 0)
        self.assertTrue(deepnight.record_result(state, q))
        self.assertFalse(deepnight.record_result(state, dict(q)))
        self.assertTrue(deepnight.record_result(state, deepnight.make_entry(1, False, False, None, 1, 0, 0)))
        self.assertTrue(deepnight.record_result(state, deepnight.make_quit_entry(2, False, None, 1, 0, 0)))
        self.assertEqual(len(state[deepnight.HISTORY_KEY]), 3)

    async def test_deep_of_night_quit_is_labelled_with_its_depth(self):
        self.ctx = self.new_ctx(DN)
        self.fake.stats["depth"] = 3
        await self.run_then(HOLD, day=2, kills=50, dn=DN, mode=2)
        await self.sync(dn=DN)
        await self.sync(dn=DN)
        h = self.history()
        self.assertEqual([(e.get("quit"), e["don"], e.get("depth"), e["day"]) for e in h], [(1, True, 3, 2)])
        self.assertIn("Deep of Night D3: quit out (Day 2", deepnight.describe(h[0]))

    # ---------------------------------------------------------------- item 2: rating
    def seed_rating(self, rating, protection_used=0):
        name = client.context_save(self.ctx)
        client.save_state(name, dict(client.load_state(name), don_rating=rating, don_protection_used=protection_used))

    async def test_ap_rating_quit_counts_as_a_loss_at_that_day(self):
        self.ctx = self.new_ctx(DN)
        self.seed_rating(2000, protection_used=1)
        self.fake.stats["depth"] = 3
        await self.run_then(HOLD, day=2, kills=50, dn=DN, mode=2)
        await self.sync(dn=DN)
        with self.assertLogs(client.logger, "INFO") as logs:
            state = await self.sync(dn=DN)
        self.assertEqual(state["don_rating"], 2000 - 300)  # Depth 3 vanilla: 400 - 100 per day survived
        self.assertIn("quit-out at Depth 3 on Day 2 counts as a loss; rating now 1700", "\n".join(logs.output))
        for _ in range(2):  # recorded once
            state = await self.sync(dn=DN)
        self.assertEqual(state["don_rating"], 1700)
        self.assertEqual(self.ctx.don_range, (1, 2))  # 1700: Depths 1-2 (ratings 0, 1000)

    async def test_quit_rating_matches_a_real_loss_and_the_penalty_setting(self):
        for penalty, expect in (("vanilla", 1800), ("gentle", 1900), ("none", 2000)):
            dn = dict(DN, loss_penalty=penalty)
            self.dir = Path(tempfile.mkdtemp(prefix="nrquit-"))
            with patch.object(client, "INSTALL_DIR", self.dir):
                self.fake = Fake()
                self.ctx = self.new_ctx(dn)
                self.seed_rating(2000, protection_used=1)
                self.fake.stats["depth"] = 2
                await self.run_then(HOLD, day=1, kills=5, dn=dn, mode=2)
                await self.sync(dn=dn)
                state = await self.sync(dn=dn)
            self.assertEqual(state["don_rating"], expect, penalty)

    async def test_normal_expedition_quit_leaves_the_rating(self):
        self.ctx = self.new_ctx(DN)
        self.seed_rating(2000)
        await self.run_then(HOLD, day=3, dn=DN, mode=0)
        await self.sync(dn=DN)
        state = await self.sync(dn=DN)
        self.assertEqual(len(self.history()), 1)
        self.assertEqual(state["don_rating"], 2000)

    async def test_deepmodifiers_live_sequence_and_concealed_results(self):
        dn = dict(DN, start_depth=3)
        self.ctx = self.new_ctx(dn)
        # First five outcomes are the verified DeepModifiers ledger (December 6).
        # Each row gives departure depth, day, win, concealment, final rating and shields used.
        runs = (
            (3, 1, False, (), 2000, 1), (3, 1, False, (), 1600, 0),
            (2, 3, True, (), 1800, 0), (2, 3, True, (), 2000, 0),
            (3, 1, False, (), 2000, 1),
            (3, 3, False, (7811, 7812), 2200, 1), (3, 3, True, (7812,), 2500, 1),
            (3, 1, False, (7811,), 2300, 1),
        )
        before = 2000
        for index, (depth, day, won, flags, after, used) in enumerate(runs, 1):
            self.fake.map = HOLD
            self.fake.stats.update(session_mode=0, session_won=0)
            await self.sync(dn=dn)
            self.fake.map = FIELD
            self.fake.concealment = set(flags)
            self.fake.stats.update(session_mode=2, depth=depth)
            await self.sync(1, dn)
            self.ctx = self.new_ctx(dn)
            self.fake.concealment.clear()  # departure flags can clear before settlement
            await self.sync(day, dn)
            self.fake.stats["expeditions"] += 1
            self.fake.stats["wins"] += int(won)
            self.fake.stats["session_won"] = int(won)
            await self.sync(day, dn)
            state = await self.sync(day, dn)
            self.assertEqual((len(state["results"]), state["don_rating"], state["don_protection_used"]),
                             (index, after, used))
            result = state["results"][-1]
            self.assertEqual((result["depth"], result["day"], result["won"]), (depth, day, won))
            self.assertEqual(result["rating"]["observed"], True)
            self.assertEqual(result["rating"]["bonus"], len(flags) * (100 if won else 200))
            correct_depth = sum(after >= threshold for threshold in dn["ratings"])
            self.assertEqual(self.ctx.don_range, (1, correct_depth))
            delta = after - before
            self.assertIn(f": {delta:+d}" if delta else ": 0 (rank protected)", deepnight.result_display(dn, result))
            self.assertEqual([msg for msg, _ in self.ctx.overlay_queue].count(deepnight.result_display(dn, result)), 1)
            before = after

    def test_loss_points_equal_the_previous_inline_formula(self):
        for penalty in ("vanilla", "gentle", "none", None):
            dn = {"loss_penalty": penalty}
            for depth in range(0, 7):
                for day in range(1, 4):
                    loss = {"vanilla": 1.0, "gentle": 0.5}.get(penalty, 0.0)
                    base = (0, 0, 200, 400, 600, 800)[max(0, min(5, depth))]
                    old = int(loss * (max(0, base - 100 * (day - 1)) if base else 0))
                    self.assertEqual(deepnight.loss_points(dn, depth, day), old, (penalty, depth, day))

    def test_solo_rating_depth_day_and_modifier_matrix(self):
        penalties = ((0, 0, 0), (200, 100, 0), (400, 300, 200), (600, 500, 400), (800, 700, 600))
        for depth, days in enumerate(penalties, 1):
            for day, penalty in enumerate(days, 1):
                for flags in ([], [7811], [7812], [7811, 7812]):
                    for won in (False, True):
                        base = 200 if won else -penalty
                        bonus = len(flags) * (100 if won else 200) if depth >= 3 else 0
                        for setting in ("vanilla", "gentle", "none"):
                            delta = base + bonus
                            if delta < 0:
                                delta = {"vanilla": delta, "gentle": delta // 2, "none": 0}[setting]
                            entry = dict(depth=depth, day=day, won=won)
                            after = deepnight.score_solo_result(dict(DN, loss_penalty=setting), {}, {}, entry, 8000, flags)
                            self.assertEqual((after, entry["rating"]["bonus"]), (8000 + delta, bonus))

    def test_configured_thresholds_protection_and_shared_slot_start_floor(self):
        dn = dict(DN, ratings=[0, 500, 1500, 3000, 5000], start_depth=5, depth_floor=True)
        for depth, shields in ((3, 1), (4, 2), (5, 2)):
            threshold = dn["ratings"][depth - 1]
            state, counters = {}, {"don_depth": depth}
            for used in range(1, shields + 1):
                entry = dict(depth=depth, day=1, won=False)
                self.assertEqual(deepnight.score_solo_result(dn, state, counters, entry, threshold, None), threshold)
                self.assertTrue(entry["rating"]["protected"])
                self.assertFalse(entry["rating"]["observed"])
                self.assertEqual(state["don_protection_used"], used)
            after = deepnight.score_solo_result(dn, state, counters, entry, threshold, [])
            self.assertLess(after, threshold)
            self.assertEqual(state["don_protection_used"], 0)
            self.assertEqual(deepnight.unlocked_range(dn, 0, after), (1, depth - 1))
            self.assertEqual(deepnight.unlocked_range(dn, 0, after, shared_slot=True), (1, 5))
        self.assertEqual(deepnight.score_solo_result(dn, {}, {"don_depth": 2},
                                                     dict(depth=2, day=1, won=False), 500, []), 500)


if __name__ == "__main__":
    unittest.main(verbosity=1)
