"""Run the packaged companion's normal sync against a simulated offline game.

Run with the Archipelago dev Python and pass the path to its source checkout.
"""
import asyncio
from importlib.machinery import PathFinder
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

world = Path(__file__).resolve().parents[1] / "player/nightreign.apworld"
sys.path.insert(0, sys.argv.pop(1))
os.environ["AP_TEST_WORLDS"] = "nightreign"
os.environ["SKIP_REQUIREMENTS_UPDATE"] = "1"


class PlayerWorld:
    @staticmethod
    def find_spec(name, path=None, target=None):
        if name == "worlds.nightreign":
            return PathFinder.find_spec(name, [str(world)])


sys.meta_path.insert(0, PlayerWorld)
from worlds.nightreign import client


class OfflineMenu(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ctx = object.__new__(client.NightreignContext)
        self.ctx.slot_data = {"everdark_unlocks": "separate_items", "expedition_rows": list(range(8))}
        self.ctx.dll_ok = False
        self.ctx.last_lock_state = self.ctx.lock_fail_since = None
        self.ctx.lock_fail_warned = False
        self.have = {"Everdark Expedition: Tricephalos", "Everdark Expedition: Augur"}
        self.ctx.received_names = lambda: self.have
        self.ctx.dll = self.dll
        for name in ("sync_overlay", "sync_minimap", "sync_abilities", "sync_starting_weapons",
                     "sync_hero_guard", "sync_remembrance_locks", "sync_chalices"):
            setattr(self.ctx, name, AsyncMock())
        self.flags = {}
        self.schedule = []
        self.requests = []
        self.manager_ready = self.rows_ready = True

    async def dll(self, path):
        route = urlsplit(path)
        query = parse_qs(route.query)
        if route.path == "/status":
            return "{}"
        if route.path == "/paramset":
            if query["name"] == ["NightBossMenuParam"]:
                self.flags[int(query["id"][0])] = int(query["u32"][0])
            return '{"ok":true}' if self.rows_ready else None
        if route.path == "/everdark":
            self.requests.append(path)
            if not self.manager_ready:
                return None
            indices = list(map(int, query["set"][0].split(",")))
            if not self.schedule:
                self.schedule.extend(indices)
            return json.dumps({"ok": True, "list": self.schedule}, separators=(",", ":"))
        if route.path == "/flags":
            return "0"
        self.fail(path)

    async def test_normal_sync_retries_and_retains_permit_gates(self):
        self.rows_ready = False
        await self.ctx.sync_once()
        self.assertFalse(self.requests)
        self.rows_ready, self.manager_ready = True, False
        await self.ctx.sync_once()
        self.assertTrue(self.ctx.everdark_schedule_warned)
        self.manager_ready = True
        await self.ctx.sync_once()
        self.assertFalse(self.ctx.everdark_schedule_warned)
        self.assertEqual(self.schedule, list(range(7)))
        self.assertEqual([i for i in self.schedule if self.flags[10+i] == 6001], [0, 3])
        self.assertEqual(self.flags[3], 6000)  # base Augur
        self.schedule[:] = [3]
        await self.ctx.sync_once()
        self.assertEqual(self.schedule, [3])
        self.schedule.clear()  # a return to the Hold that clears the list
        await self.ctx.sync_once()
        self.assertEqual(self.schedule, list(range(7)))
        self.assertTrue(all("force" not in request for request in self.requests))

    async def test_follow_base_and_disconnected_slot(self):
        self.ctx.slot_data.update(everdark_unlocks="follow_base", expedition_rows=list(range(10)))
        self.have.add("Expedition: Augur")
        await self.ctx.sync_once()
        self.assertEqual(self.schedule, [0, 1, 2, 3, 4, 5, 6, 8])
        self.assertEqual((self.flags[10], self.flags[13], self.flags[11]), (150, 153, 6000))
        self.ctx.slot_data = {}
        self.requests.clear()
        await self.ctx.sync_once()
        self.assertFalse(self.requests)


if __name__ == "__main__":
    unittest.main()
